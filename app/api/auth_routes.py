import logging
import secrets
from datetime import UTC, datetime, timedelta
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.auditing import criar_evento_auditoria
from app.auth import (
    CSRF_COOKIE,
    SESSION_COOKIE,
    UsuarioAtualDep,
    consumir_codigo_recuperacao,
    consumir_tempo_hash,
    consumir_totp,
    criar_sessao,
    definir_cookies_sessao,
    exigir_csrf,
    fora_do_loop,
    hash_senha,
    hash_token,
    normalizar_modulos_plano,
    registrar_falha_login,
    verificar_senha,
)
from app.database import aplicar_contexto_autenticacao, get_session
from app.emailing import enviar_recuperacao_senha
from app.marca import css_marca, marca_organizacao, nome_escritorio_para_email
from app.models import (
    ConviteOrganizacao,
    Organizacao,
    PermissaoOperacoes,
    SessaoOperacoes,
    TokenRecuperacaoSenha,
    UsuarioOperacoes,
)
from app.password_recovery import invalidar_links_recuperacao
from app.permissions import CHAVES_PERMISSAO, destino_inicial, permissoes_do_perfil
from app.proxy import cliente_ip
from app.ratelimit import RateLimiter
from app.security_ext import (
    gerar_segredo_totp,
    passo_totp,
    proteger_segredo,
    revelar_segredo,
    uri_totp,
    validar_forca_senha,
    versao_chave_atual,
)
from app.settings import TAMANHO_MINIMO_SENHA, get_settings
from app.storage import StorageError, read_bytes
from app.tenancy import aplicar_contexto_tenant, validar_limite_usuarios

router = APIRouter(prefix="/v1/auth", tags=["autenticacao"])
logger = logging.getLogger(__name__)
limitar_login = RateLimiter(limite=10, janela_segundos=60, escopo="login", sensivel=True)
limitar_recuperacao = RateLimiter(limite=5, janela_segundos=300, escopo="recuperacao", sensivel=True)
limitar_mfa = RateLimiter(limite=10, janela_segundos=300, escopo="mfa", sensivel=True)
# Quanto tempo o segredo novo pode ficar pendente durante a troca do autenticador (auditoria S03).
PRAZO_TROCA_MFA = timedelta(minutes=15)
# Auditoria de seguranca (13/10/2026, item 9): redefinir senha e aceitar convite
# eram publicas e sem limite. Os tokens sao fortes (inviavel adivinhar), mas sem
# limite qualquer IP podia martelar o endpoint e o banco indefinidamente.
limitar_redefinicao = RateLimiter(limite=10, janela_segundos=300, escopo="redefinicao")
limitar_convite = RateLimiter(limite=10, janela_segundos=300, escopo="convite")


class LoginInput(BaseModel):
    identificador: str = Field(min_length=2, max_length=254)
    senha: str = Field(min_length=1, max_length=200)
    codigo_mfa: str | None = Field(default=None, min_length=6, max_length=20)
    proximo: str | None = Field(default=None, max_length=200)


def _destino_solicitado(caminho: str | None) -> str | None:
    """Só aceita caminho interno ("/..." sem "//"): evita redirecionamento aberto."""
    if not caminho or not caminho.startswith("/") or caminho.startswith("//") or "\\" in caminho:
        return None
    return caminho


class TrocarSenhaInput(BaseModel):
    senha_atual: str = Field(min_length=1, max_length=200)
    # A validação ocorre dentro da rota para permitir mensagem simples e auditoria
    # das recusas. Senhas nunca são incluídas no evento de auditoria.
    nova_senha: str = Field(min_length=1, max_length=200)


class RecuperacaoInput(BaseModel):
    email: str = Field(min_length=3, max_length=254)


class RedefinirSenhaInput(BaseModel):
    token: str = Field(min_length=20, max_length=300)
    nova_senha: str = Field(min_length=TAMANHO_MINIMO_SENHA, max_length=200)

    _senha_forte = field_validator("nova_senha")(validar_forca_senha)


class CodigoMfaInput(BaseModel):
    codigo: str = Field(min_length=6, max_length=20)


class IniciarMfaInput(BaseModel):
    # Obrigatório só para SUBSTITUIR um MFA já ativo (auditoria externa A01).
    codigo: str | None = Field(default=None, max_length=20)


class AceitarConviteInput(BaseModel):
    token: str = Field(min_length=20, max_length=300)
    nome: str = Field(min_length=2, max_length=150)
    usuario: str = Field(pattern=r"^[a-zA-Z0-9._-]{2,80}$")
    senha: str = Field(min_length=TAMANHO_MINIMO_SENHA, max_length=200)

    _senha_forte = field_validator("senha")(validar_forca_senha)


def _resposta_usuario(usuario: UsuarioOperacoes) -> dict:
    permissoes = frozenset(p.chave for p in usuario.permissoes)
    return {
        "id": usuario.id,
        "nome": usuario.nome,
        "usuario": usuario.usuario,
        "email": usuario.email,
        "departamento": usuario.departamento,
        "perfil": usuario.perfil,
        "permissoes": sorted(permissoes),
        "destino": destino_inicial(usuario.perfil, permissoes),
        "alterar_senha": usuario.alterar_senha,
        "mfa_ativo": usuario.mfa_ativo,
        "superadmin": usuario.superadmin,
        "organizacao": {
            "id": usuario.organizacao.id,
            "nome": usuario.organizacao.nome,
            "slug": usuario.organizacao.slug,
            "plano": usuario.organizacao.plano.nome,
            "modulos": sorted(normalizar_modulos_plano(usuario.organizacao.plano.modulos)),
            # Fase 19.1 (white-label): o painel aplica nome, logo e cor do
            # escritório do usuário logado -- ver app.marca.
            "marca": {
                **marca_organizacao(usuario.organizacao),
                # Endereço autenticado: não depende do domínio estar verificado.
                "logo_url": logo_url_painel(usuario.organizacao),
            },
        },
    }


async def _auditar(
    session: AsyncSession,
    request: Request,
    ator: str,
    acao: str,
    sucesso: bool,
    detalhes: dict,
    status_http: int | None = None,
) -> None:
    from app.auth import hash_ip

    session.add(
        criar_evento_auditoria(
            # A org vem do contexto de tenant já aplicado (session.info), não de
            # request.state.auth_user — que é None no login falho e fazia a linha de
            # auditoria nascer com org nula, violando o RLS na leitura do RETURNING.
            organizacao_id=session.info.get("organizacao_id"),
            ator=ator[:150],
            acao=acao[:20],
            recurso="autenticacao",
            resource_type="autenticacao",
            resource_id=detalhes.get("usuario_id"),
            actor_id=detalhes.get("usuario_id") if sucesso else None,
            sucesso=sucesso,
            status_http=status_http or (200 if sucesso else 401),
            ip_hash=hash_ip(cliente_ip(request)),
            detalhes=detalhes,
        )
    )


@router.post("/login")
async def login(
    dados: LoginInput,
    request: Request,
    response: Response,
    session: AsyncSession = Depends(get_session),
) -> dict:
    cliente = cliente_ip(request)
    limitar_login.aplicar(cliente)
    ident = dados.identificador.strip().lower()
    await aplicar_contexto_autenticacao(session, "login", ident)
    usuario = (
        await session.execute(
            select(UsuarioOperacoes)
            .options(selectinload(UsuarioOperacoes.permissoes))
            .where(or_(UsuarioOperacoes.usuario == ident, UsuarioOperacoes.email == ident))
        )
    ).scalar_one_or_none()
    agora = datetime.now(UTC)
    # Geração da senha lida JUNTO com o hash que será verificado: a sessão nasce com ela (A04).
    versao_senha_lida = (usuario.senha_versao or 1) if usuario is not None else 1
    # Achado do usuário (23/09/2026): a mensagem "Código MFA inválido ou
    # ausente" aparecia até com senha certa, na primeira etapa normal do
    # login em duas etapas (o campo de código só existe na tela depois da
    # senha ser aceita) -- parecia um erro de senha, e cada envio nessa
    # etapa normal ainda contava como tentativa falha pro bloqueio de 5
    # tentativas, penalizando quem usa MFA mais rápido que quem não usa.
    if usuario is not None and usuario.ativo:
        senha_valida = await fora_do_loop(verificar_senha, usuario.senha_hash, dados.senha)
    else:
        # Usuário inexistente/inativo: gasta o mesmo tempo de Argon2 para a
        # resposta não denunciar, pelo tempo, se a conta existe.
        await fora_do_loop(consumir_tempo_hash)
        senha_valida = False
    valido = senha_valida
    if valido and usuario.senha_temporaria_expira_em and usuario.senha_temporaria_expira_em <= agora:
        await aplicar_contexto_tenant(session, usuario.organizacao_id, superadmin=usuario.superadmin)
        await _auditar(session, request, ident, "LOGIN_NEGADO", False, {"motivo": "senha_temporaria_expirada"})
        await session.commit()
        raise HTTPException(
            401, "Senha temporária expirada. Solicite uma nova a um administrador ou recupere por e-mail."
        )
    segredo_mfa = None
    codigo_mfa_informado = bool((dados.codigo_mfa or "").strip())
    aguardando_mfa = False
    if valido and usuario.mfa_ativo:
        if not codigo_mfa_informado:
            valido = False
            aguardando_mfa = True
        else:
            codigo = dados.codigo_mfa or ""
            segredo_mfa = revelar_segredo(usuario.mfa_segredo or "")
            valido = await consumir_totp(session, usuario, segredo_mfa, codigo)
            hash_codigo = hash_token(codigo.upper())
            if not valido and hash_codigo in (usuario.codigos_recuperacao or []):
                valido = await consumir_codigo_recuperacao(session, usuario, hash_codigo)
            if valido and usuario.mfa_segredo_versao != versao_chave_atual():
                usuario.mfa_segredo = proteger_segredo(segredo_mfa)
                usuario.mfa_segredo_versao = versao_chave_atual()
    if usuario is not None and usuario.bloqueado_ate and usuario.bloqueado_ate > agora:
        valido = False
        aguardando_mfa = False
    if aguardando_mfa:
        # Senha certa, só falta o código -- etapa normal do fluxo, não uma
        # tentativa errada: não penaliza o bloqueio nem audita como falha.
        request.state.auth_user = None
        await aplicar_contexto_tenant(
            session,
            usuario.organizacao_id if usuario else get_settings().default_organization_id,
        )
        raise HTTPException(status_code=401, detail="Informe o código do seu autenticador")
    if not valido:
        request.state.auth_user = None
        await aplicar_contexto_tenant(
            session,
            usuario.organizacao_id if usuario else get_settings().default_organization_id,
        )
        # Auditoria S05: a contagem e o bloqueio são decididos pelo banco, num único UPDATE atômico, e
        # tentativas feitas com a conta já bloqueada não contam nem prolongam o bloqueio.
        bloqueou = False
        if usuario is not None and not (usuario.bloqueado_ate and usuario.bloqueado_ate > agora):
            bloqueou = await registrar_falha_login(session, UsuarioOperacoes, usuario.id, agora)
        await _auditar(
            session,
            request,
            ident or "anonimo",
            "BLOQUEIO" if bloqueou else "LOGIN_NEGADO",
            False,
            {"motivo": "excesso_tentativas" if bloqueou else "credenciais_invalidas"},
        )
        await session.commit()
        detalhe = (
            "Código MFA inválido" if usuario and usuario.mfa_ativo and senha_valida else "Usuário ou senha inválidos"
        )
        raise HTTPException(status_code=401, detail=detalhe)
    usuario.tentativas_falhas = 0
    usuario.bloqueado_ate = None
    usuario.ultimo_login_em = agora
    request.state.auth_user = type("LoginTenant", (), {"organizacao_id": usuario.organizacao_id})()
    await aplicar_contexto_tenant(session, usuario.organizacao_id, superadmin=usuario.superadmin)
    sessao, token, csrf = criar_sessao(usuario.id, request, senha_versao=versao_senha_lida)
    session.add(sessao)
    await _auditar(session, request, usuario.email, "LOGIN", True, {"usuario_id": usuario.id})
    await session.commit()
    definir_cookies_sessao(response, token, csrf, request)
    return {
        "usuario": _resposta_usuario(usuario),
        "destino": (
            "/alterar-senha"
            if usuario.alterar_senha
            else (
                _destino_solicitado(dados.proximo)
                or destino_inicial(usuario.perfil, frozenset(p.chave for p in usuario.permissoes))
            )
        ),
    }


@router.get("/me")
async def me(usuario: UsuarioAtualDep, session: AsyncSession = Depends(get_session)) -> dict:
    registro = (
        await session.execute(
            select(UsuarioOperacoes)
            .options(selectinload(UsuarioOperacoes.permissoes))
            .where(UsuarioOperacoes.id == usuario.id)
        )
    ).scalar_one()
    resposta = _resposta_usuario(registro)
    # As chaves efetivas do painel seguem a mesma regra da API, inclusive
    # quando a organização tem módulos diferentes dos padrões do plano.
    permissoes_efetivas = {chave for chave in CHAVES_PERMISSAO if usuario.pode_no_plano(chave)}
    resposta["permissoes_efetivas"] = sorted(permissoes_efetivas)
    resposta["destino"] = destino_inicial(usuario.perfil, permissoes_efetivas)
    return resposta


@router.get("/me/marca.css")
async def marca_css_painel(usuario: UsuarioAtualDep, session: AsyncSession = Depends(get_session)) -> Response:
    """Cor e logo do escritório do usuário logado para o painel (Fase 19.1).
    Servido como recurso 'self' porque o CSP bloqueia estilo inline."""
    organizacao = await session.get(Organizacao, usuario.organizacao_id)
    css = css_marca(organizacao.branding if organizacao else None, painel=True)
    return Response(content=css, media_type="text/css", headers={"Cache-Control": "no-store"})


@router.get("/me/logo")
async def logo_painel(usuario: UsuarioAtualDep, session: AsyncSession = Depends(get_session)) -> Response:
    """Logotipo enviado pelo escritório do usuário logado, para o painel e a
    prévia em Confiabilidade e LGPD. O /v1/tenant/logo público identifica o
    escritório pelo domínio e, em produção, recusa domínio não verificado --
    no painel a prévia ficava vazia (achado do usuário, 30/09/2026)."""
    organizacao = await session.get(Organizacao, usuario.organizacao_id)
    item = ((organizacao.branding if organizacao else None) or {}).get("logo_asset") or {}
    localizacao = item.get("localizacao")
    if not localizacao:
        raise HTTPException(404, "Logotipo não configurado")
    try:
        conteudo = read_bytes(localizacao)
    except (OSError, StorageError):
        raise HTTPException(404, "Logotipo não encontrado") from None
    return Response(
        content=conteudo,
        media_type="image/png",
        headers={
            "Cache-Control": "private, max-age=86400",
            "Content-Security-Policy": "default-src 'none'; sandbox",
            "X-Content-Type-Options": "nosniff",
        },
    )


def logo_url_painel(organizacao: Organizacao | None) -> str | None:
    """Endereço da logo para o painel: o autenticado quando o escritório
    enviou uma imagem e ela é a logo ativa; senão, a URL configurada. Um
    logo_asset antigo não prevalece sobre uma URL externa trocada depois."""
    branding = (organizacao.branding if organizacao else None) or {}
    asset = branding.get("logo_asset") or {}
    logo_url = branding.get("logo_url") or ""
    if asset.get("localizacao") and (not logo_url or logo_url.startswith("/v1/tenant/logo")):
        return f"/v1/auth/me/logo?v={(asset.get('sha256') or '')[:16]}"
    return branding.get("logo_url")


@router.get("/csrf")
async def renovar_csrf(
    response: Response, usuario: UsuarioAtualDep, session: AsyncSession = Depends(get_session)
) -> dict:
    sessao = await session.get(SessaoOperacoes, usuario.sessao_id)
    if sessao is None or sessao.revogada_em is not None:
        raise HTTPException(status_code=401, detail="Sessao invalida")
    token = secrets.token_urlsafe(32)
    sessao.csrf_hash = hash_token(token)
    await session.commit()
    settings = get_settings()
    secure = settings.app_env.lower() == "production" or settings.admin_force_https
    response.set_cookie(
        CSRF_COOKIE,
        token,
        httponly=False,
        secure=secure,
        samesite="lax",
        max_age=settings.session_duration_hours * 3600,
        path="/",
    )
    return {"csrf_token": token}


@router.post("/logout")
async def logout(
    request: Request,
    response: Response,
    usuario: UsuarioAtualDep,
    session: AsyncSession = Depends(get_session),
) -> dict:
    exigir_csrf(request, usuario)
    sessao = await session.get(SessaoOperacoes, usuario.sessao_id)
    if sessao:
        sessao.revogada_em = datetime.now(UTC)
        sessao.motivo_revogacao = "logout"
    await _auditar(session, request, usuario.email, "LOGOUT", True, {"usuario_id": usuario.id})
    await session.commit()
    response.delete_cookie(SESSION_COOKIE, path="/")
    response.delete_cookie(CSRF_COOKIE, path="/")
    return {"status": "ok"}


@router.post("/trocar-senha")
async def trocar_senha(
    dados: TrocarSenhaInput,
    request: Request,
    usuario: UsuarioAtualDep,
    session: AsyncSession = Depends(get_session),
) -> dict:
    exigir_csrf(request, usuario)
    erro_forca = None
    if len(dados.nova_senha) < TAMANHO_MINIMO_SENHA:
        erro_forca = f"A nova senha deve ter pelo menos {TAMANHO_MINIMO_SENHA} caracteres"
    else:
        try:
            validar_forca_senha(dados.nova_senha)
        except ValueError as exc:
            erro_forca = str(exc)
    if erro_forca:
        await _auditar(
            session,
            request,
            usuario.email,
            "TROCA_SENHA_NEGADA",
            False,
            {"usuario_id": usuario.id, "motivo": "senha_fraca"},
            status_http=422,
        )
        await session.commit()
        raise HTTPException(status_code=422, detail=erro_forca)
    registro = await session.get(UsuarioOperacoes, usuario.id, with_for_update=True, populate_existing=True)
    if not registro or not await fora_do_loop(verificar_senha, registro.senha_hash, dados.senha_atual):
        await _auditar(
            session,
            request,
            usuario.email,
            "TROCA_SENHA_NEGADA",
            False,
            {"usuario_id": usuario.id, "motivo": "senha_atual_invalida"},
            status_http=400,
        )
        await session.commit()
        raise HTTPException(status_code=400, detail="Senha atual inválida")
    if dados.nova_senha == dados.senha_atual:
        await _auditar(
            session,
            request,
            usuario.email,
            "TROCA_SENHA_NEGADA",
            False,
            {"usuario_id": usuario.id, "motivo": "senha_reutilizada"},
            status_http=400,
        )
        await session.commit()
        raise HTTPException(status_code=400, detail="A nova senha deve ser diferente")
    registro.senha_hash = hash_senha(dados.nova_senha)
    registro.alterar_senha = False
    registro.senha_temporaria_expira_em = None
    await invalidar_links_recuperacao(session, registro.id)
    # Incremento feito pelo BANCO (SET senha_versao = senha_versao + 1), não lido e somado em Python:
    # duas trocas simultâneas lendo a mesma geração gravariam o mesmo número (revisão do Codex, PR #192).
    registro.senha_versao = UsuarioOperacoes.senha_versao + 1
    await session.execute(
        update(SessaoOperacoes)
        .where(
            SessaoOperacoes.usuario_id == usuario.id,
            SessaoOperacoes.id != usuario.sessao_id,
            SessaoOperacoes.revogada_em.is_(None),
        )
        .values(revogada_em=datetime.now(UTC), motivo_revogacao="troca_senha")
    )
    # A sessão em uso continua válida: passa para a nova geração, lida do próprio banco (o execute faz
    # autoflush do incremento acima na mesma transação).
    await session.execute(
        update(SessaoOperacoes)
        .where(SessaoOperacoes.id == usuario.sessao_id)
        .values(
            senha_versao=select(UsuarioOperacoes.senha_versao)
            .where(UsuarioOperacoes.id == usuario.id)
            .scalar_subquery()
        )
    )
    await _auditar(session, request, usuario.email, "TROCA_SENHA", True, {"usuario_id": usuario.id})
    await session.commit()
    return {
        "status": "ok",
        "destino": destino_inicial(usuario.perfil, usuario.permissoes),
    }


@router.post("/recuperacao/solicitar")
async def solicitar_recuperacao(
    dados: RecuperacaoInput,
    request: Request,
    session: AsyncSession = Depends(get_session),
) -> dict:
    limitar_recuperacao.aplicar(cliente_ip(request))
    settings = get_settings()
    if settings.app_env.lower() == "production":
        # Verificação global, antes de buscar a conta: não revela quais e-mails existem.
        try:
            url = urlsplit(settings.app_public_url)
            url_valida = (
                url.scheme == "https"
                and bool(url.hostname)
                and url.hostname not in {"localhost", "127.0.0.1", "::1"}
                and not url.username
                and not url.password
                and not url.query
                and not url.fragment
            )
        except ValueError:
            url_valida = False
        if not settings.email_enabled or not url_valida:
            logger.error("Recuperação por e-mail indisponível: revise EMAIL_ENABLED e APP_PUBLIC_URL")
            raise HTTPException(
                503,
                "Recuperação por e-mail indisponível. Peça a um administrador para redefinir sua senha no painel de usuários.",
            )
    email = dados.email.strip().lower()
    await aplicar_contexto_autenticacao(session, "recuperacao_email", email)
    usuario = (
        await session.execute(
            select(UsuarioOperacoes).where(
                UsuarioOperacoes.email == email,
                UsuarioOperacoes.ativo.is_(True),
            )
        )
    ).scalar_one_or_none()
    resposta = {
        "status": "ok",
        "mensagem": "Se a conta estiver ativa e o envio estiver disponível, você receberá um link de recuperação. Use somente o e-mail mais recente. Se ele não chegar, peça a um administrador para redefinir sua senha no painel de usuários.",
    }
    if usuario:
        await aplicar_contexto_tenant(
            session,
            usuario.organizacao_id,
            superadmin=usuario.superadmin,
        )
        await session.refresh(usuario, with_for_update=True)
        if not usuario.ativo:
            return resposta
        token = secrets.token_urlsafe(48)
        agora = datetime.now(UTC)
        await session.execute(
            update(TokenRecuperacaoSenha)
            .where(
                TokenRecuperacaoSenha.usuario_id == usuario.id,
                TokenRecuperacaoSenha.usado_em.is_(None),
            )
            .values(usado_em=agora)
        )
        session.add(
            TokenRecuperacaoSenha(
                usuario_id=usuario.id,
                token_hash=hash_token(token),
                expira_em=datetime.now(UTC) + timedelta(minutes=get_settings().password_reset_minutes),
            )
        )
        await _auditar(
            session,
            request,
            usuario.email,
            "RECUPERACAO_SOLICITADA",
            True,
            {"usuario_id": usuario.id},
        )
        # Fase 19.3: resolvido antes do commit, ainda no contexto do tenant.
        nome_escritorio = await nome_escritorio_para_email(session, usuario.organizacao_id)
        await session.commit()
        settings = get_settings()
        if settings.email_enabled:
            try:
                await enviar_recuperacao_senha(usuario.email, usuario.nome, token, organizacao_nome=nome_escritorio)
            except Exception:
                # A resposta continua genérica para não revelar se a conta existe.
                # O token nunca é incluído no log.
                logger.exception("Falha ao enviar e-mail de recuperação de senha")
        elif settings.app_env.lower() != "production":
            resposta["token_teste_local"] = token
    return resposta


@router.post("/recuperacao/redefinir")
async def redefinir_senha(
    dados: RedefinirSenhaInput,
    request: Request,
    session: AsyncSession = Depends(get_session),
) -> dict:
    limitar_redefinicao.aplicar(cliente_ip(request))
    agora = datetime.now(UTC)
    token_hash = hash_token(dados.token)
    await aplicar_contexto_autenticacao(session, "recuperacao_token", token_hash)
    # O SELECT é permitido antes de resolver o tenant (policy de bootstrap);
    # o UPDATE do token, não -- o RLS exige o tenant resolvido. Por isso
    # localizamos o token/usuário primeiro, aplicamos o contexto do tenant e só
    # então consumimos o token (revisão do Codex no PR #173).
    item = (
        await session.execute(
            select(TokenRecuperacaoSenha).where(
                TokenRecuperacaoSenha.token_hash == token_hash,
                TokenRecuperacaoSenha.usado_em.is_(None),
                TokenRecuperacaoSenha.expira_em > agora,
            )
        )
    ).scalar_one_or_none()
    if not item:
        raise HTTPException(400, "Token inválido ou expirado")
    usuario = await session.get(UsuarioOperacoes, item.usuario_id)
    if not usuario:
        raise HTTPException(400, "Token invalido ou expirado")
    await aplicar_contexto_tenant(session, usuario.organizacao_id, superadmin=usuario.superadmin)
    await session.refresh(usuario, with_for_update=True)
    if not usuario.ativo:
        raise HTTPException(400, "Token inválido ou expirado")
    # Achado 8 da auditoria: consumo atômico do token (UPDATE condicional +
    # rowcount) -- já sob o tenant resolvido, satisfazendo o RLS. Duas
    # requisições simultâneas com o mesmo token não passam mais as duas.
    consumo = await session.execute(
        update(TokenRecuperacaoSenha)
        .where(
            TokenRecuperacaoSenha.id == item.id,
            TokenRecuperacaoSenha.usado_em.is_(None),
            TokenRecuperacaoSenha.expira_em > datetime.now(UTC),
        )
        .values(usado_em=agora)
        .returning(TokenRecuperacaoSenha.id)
    )
    if consumo.first() is None:
        raise HTTPException(400, "Token inválido ou expirado")
    usuario.senha_hash = hash_senha(dados.nova_senha)
    usuario.senha_versao = UsuarioOperacoes.senha_versao + 1  # incremento atômico no banco
    usuario.alterar_senha = False
    usuario.senha_temporaria_expira_em = None
    usuario.tentativas_falhas = 0
    usuario.bloqueado_ate = None
    await invalidar_links_recuperacao(session, usuario.id)
    await session.execute(
        update(SessaoOperacoes)
        .where(SessaoOperacoes.usuario_id == usuario.id, SessaoOperacoes.revogada_em.is_(None))
        .values(revogada_em=agora, motivo_revogacao="recuperacao_senha")
    )
    await _auditar(
        session,
        request,
        usuario.email,
        "RECUPERACAO_CONCLUIDA",
        True,
        {"usuario_id": usuario.id},
    )
    await session.commit()
    return {"status": "ok"}


@router.post("/mfa/iniciar")
async def iniciar_mfa(
    request: Request,
    usuario: UsuarioAtualDep,
    session: AsyncSession = Depends(get_session),
    dados: IniciarMfaInput | None = None,
) -> dict:
    limitar_mfa.aplicar(f"usuario:{usuario.id}")
    exigir_csrf(request, usuario)
    registro = await session.get(UsuarioOperacoes, usuario.id)
    segredo = gerar_segredo_totp()
    if registro.mfa_ativo:
        # Substituir o segundo fator exige provar o fator atual: sem isso, quem controla
        # uma sessão roubada trocaria o MFA por um segredo que ele conhece (auditoria A01).
        codigo = ((dados.codigo if dados else None) or "").strip()
        segredo_atual = revelar_segredo(registro.mfa_segredo or "")
        if not codigo or not await consumir_totp(session, registro, segredo_atual, codigo):
            await _auditar(session, request, usuario.email, "MFA_SUBST_NEGADA", False, {})
            await session.commit()
            raise HTTPException(403, "Para substituir o MFA ativo, informe o código atual do autenticador")
        # Auditoria S03: o fator ativo continua valendo. O segredo novo fica PENDENTE e só substitui o
        # atual quando for confirmado; abandonar a troca não derruba a proteção da conta.
        registro.mfa_segredo_pendente = proteger_segredo(segredo)
        registro.mfa_pendente_expira_em = datetime.now(UTC) + PRAZO_TROCA_MFA
    else:
        registro.mfa_segredo = proteger_segredo(segredo)
        registro.mfa_segredo_versao = versao_chave_atual()
        registro.mfa_segredo_pendente = None
        registro.mfa_pendente_expira_em = None
    await _auditar(session, request, usuario.email, "MFA_INICIADO", True, {})
    await session.commit()
    return {
        "segredo": segredo,
        "uri": uri_totp(segredo, registro.email),
        "status": "aguardando_confirmacao",
    }


async def _revogar_outras_sessoes(session: AsyncSession, usuario: UsuarioAtualDep) -> None:
    """Depois de mudar o segundo fator, encerra as demais sessões da conta (auditoria S02)."""
    await session.execute(
        update(SessaoOperacoes)
        .where(
            SessaoOperacoes.usuario_id == usuario.id,
            SessaoOperacoes.id != usuario.sessao_id,
            SessaoOperacoes.revogada_em.is_(None),
        )
        .values(revogada_em=datetime.now(UTC), motivo_revogacao="mfa_alterado")
    )


@router.post("/mfa/confirmar")
async def confirmar_mfa(
    dados: CodigoMfaInput,
    request: Request,
    usuario: UsuarioAtualDep,
    session: AsyncSession = Depends(get_session),
) -> dict:
    limitar_mfa.aplicar(f"usuario:{usuario.id}")
    exigir_csrf(request, usuario)
    registro = await session.get(UsuarioOperacoes, usuario.id)
    agora = datetime.now(UTC)
    troca = bool(
        registro.mfa_segredo_pendente and registro.mfa_pendente_expira_em and registro.mfa_pendente_expira_em > agora
    )
    if troca:
        # Segredo novo: ninguém usou códigos dele ainda, então o passo aceito só precisa ser registrado
        # (sob trava, para duas confirmações simultâneas não passarem juntas).
        await aplicar_contexto_tenant(session, registro.organizacao_id, superadmin=registro.superadmin)
        await session.refresh(registro, with_for_update=True)
        # Relê o estado sob a trava: outra confirmação simultânea pode já ter consumido o pendente.
        if not (
            registro.mfa_segredo_pendente
            and registro.mfa_pendente_expira_em
            and registro.mfa_pendente_expira_em > agora
        ):
            raise HTTPException(400, "Código MFA inválido")
        passo = passo_totp(revelar_segredo(registro.mfa_segredo_pendente), dados.codigo)
        if passo is None:
            raise HTTPException(400, "Código MFA inválido")
        registro.mfa_segredo = registro.mfa_segredo_pendente
        registro.mfa_segredo_versao = versao_chave_atual()
        registro.mfa_segredo_pendente = None
        registro.mfa_pendente_expira_em = None
        registro.mfa_ultimo_passo = passo
    elif not registro.mfa_segredo or not await consumir_totp(
        session, registro, revelar_segredo(registro.mfa_segredo), dados.codigo
    ):
        raise HTTPException(400, "Código MFA inválido")
    codigos = [secrets.token_hex(5).upper() for _ in range(8)]
    registro.codigos_recuperacao = [hash_token(c) for c in codigos]
    registro.mfa_ativo = True
    await _revogar_outras_sessoes(session, usuario)
    await _auditar(session, request, usuario.email, "MFA_ATIVADO", True, {"troca": troca})
    await session.commit()
    return {
        "status": "ativo",
        "codigos_recuperacao": codigos,
        "destino": destino_inicial(usuario.perfil, usuario.permissoes),
    }


@router.delete("/mfa")
async def desativar_mfa(
    dados: CodigoMfaInput,
    request: Request,
    usuario: UsuarioAtualDep,
    session: AsyncSession = Depends(get_session),
) -> dict:
    # Auditoria S02: limite compartilhado por conta (Redis, atômico), como iniciar e confirmar.
    limitar_mfa.aplicar(f"usuario:{usuario.id}")
    exigir_csrf(request, usuario)
    registro = await session.get(UsuarioOperacoes, usuario.id)
    if not registro.mfa_ativo or not await consumir_totp(
        session, registro, revelar_segredo(registro.mfa_segredo or ""), dados.codigo
    ):
        await _auditar(session, request, usuario.email, "MFA_DESATIV_NEGADO", False, {})
        await session.commit()
        raise HTTPException(400, "Código MFA inválido")
    registro.mfa_ativo = False
    registro.mfa_segredo = None
    registro.mfa_segredo_versao = None
    registro.mfa_segredo_pendente = None
    registro.mfa_pendente_expira_em = None
    registro.mfa_ultimo_passo = None
    registro.codigos_recuperacao = []
    await _revogar_outras_sessoes(session, usuario)
    await _auditar(session, request, usuario.email, "MFA_DESATIVADO", True, {})
    await session.commit()
    return {"status": "desativado"}


@router.post("/convites/aceitar", status_code=201)
async def aceitar_convite(
    dados: AceitarConviteInput,
    request: Request,
    session: AsyncSession = Depends(get_session),
) -> dict:
    limitar_convite.aplicar(cliente_ip(request))
    agora = datetime.now(UTC)
    token_hash = hash_token(dados.token)
    await aplicar_contexto_autenticacao(session, "convite", token_hash)
    convite = (
        await session.execute(
            select(ConviteOrganizacao).where(
                ConviteOrganizacao.token_hash == token_hash,
                ConviteOrganizacao.aceito_em.is_(None),
                ConviteOrganizacao.expira_em > agora,
            )
        )
    ).scalar_one_or_none()
    if not convite:
        raise HTTPException(400, "Convite inválido ou expirado")
    await aplicar_contexto_tenant(session, convite.organizacao_id)
    duplicado = (
        await session.execute(
            select(UsuarioOperacoes.id).where(
                or_(
                    UsuarioOperacoes.usuario == dados.usuario.lower(),
                    UsuarioOperacoes.email == convite.email,
                )
            )
        )
    ).scalar_one_or_none()
    if duplicado:
        raise HTTPException(409, "Usuário ou e-mail já cadastrado")
    await validar_limite_usuarios(session, convite.organizacao_id)
    registro = UsuarioOperacoes(
        organizacao_id=convite.organizacao_id,
        nome=dados.nome.strip(),
        usuario=dados.usuario.lower(),
        email=convite.email,
        perfil=convite.perfil,
        senha_hash=hash_senha(dados.senha),
        alterar_senha=False,
        criado_por="convite",
    )
    chaves_convite = (
        permissoes_do_perfil(convite.perfil)
        if convite.perfil in {"financeiro", "ceo", "tech"}
        else frozenset(convite.permissoes or [])
    )
    if chaves_convite:
        registro.permissoes = list(
            (
                await session.execute(select(PermissaoOperacoes).where(PermissaoOperacoes.chave.in_(chaves_convite)))
            ).scalars()
        )
    session.add(registro)
    convite.aceito_em = agora
    await session.commit()
    return {"status": "aceito", "usuario": registro.usuario}
