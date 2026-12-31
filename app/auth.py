import asyncio
import hashlib
import hmac
import secrets
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Annotated

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerifyMismatchError
from fastapi import Depends, HTTPException, Request, Response, status
from sqlalchemy import case, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.database import aplicar_contexto_autenticacao, get_session
from app.models import SessaoOperacoes, UsuarioOperacoes
from app.permissions import CHAVES_PERMISSAO, permissoes_efetivas
from app.proxy import cliente_ip, requisicao_https
from app.ratelimit import RateLimiter
from app.security_ext import passo_totp
from app.settings import get_settings
from app.tenancy import aplicar_contexto_tenant

SESSION_COOKIE = "zr_session"
CSRF_COOKIE = "zr_csrf"
SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})
_password_hasher = PasswordHasher(time_cost=3, memory_cost=65536, parallelism=2)
# Hash descartável para gastar o mesmo tempo de Argon2 quando o usuário não
# existe/está inativo -- evita enumeração de contas pelo tempo de resposta.
_HASH_FALSO = _password_hasher.hash("hash-descartavel-para-tempo-constante")
_limitar_acoes = RateLimiter(limite=60, janela_segundos=60, escopo="sessao-admin")
MODULO_POR_PERMISSAO = {
    "leads": "leads",
    "validation": "validacao",
    "risk": "risco",
    "ai": "ia",
    "learning": "aprendizado",
    "users": "usuarios",
    "rpi": "rpi",
    "production": "producao",
    "audit": "producao",
    "crm": "crm",
    "prospeccao": "prospeccao",
    "portfolio": "processos_monitorados",
    "legal": "operacao_juridica",
    "finance": "financeiro",
}
MODULO_ALIASES = {"portfolio": "processos_monitorados", "legal": "operacao_juridica"}


def normalizar_modulos_plano(modulos: list[str] | tuple[str, ...] | None) -> frozenset[str]:
    """Normaliza aliases legados sem alterar a configuração persistida do plano."""
    return frozenset(MODULO_ALIASES.get(modulo, modulo) for modulo in (modulos or []))


@dataclass(frozen=True)
class UsuarioAutenticado:
    id: int
    nome: str
    usuario: str
    email: str
    perfil: str
    permissoes: frozenset[str]
    alterar_senha: bool
    sessao_id: int
    csrf_hash: str
    organizacao_id: int = 1
    organizacao_slug: str = "ze-registra"
    departamento: str | None = None
    superadmin: bool = False
    mfa_ativo: bool = False
    modulos_plano: frozenset[str] = frozenset(
        {
            "consulta",
            "leads",
            "crm",
            "prospeccao",
            "processos_monitorados",
            "operacao_juridica",
            "validacao",
            "risco",
            "ia",
            "aprendizado",
            "usuarios",
            "rpi",
            "producao",
            "financeiro",
        }
    )

    @property
    def ator(self) -> str:
        return self.email

    def pode(self, chave: str) -> bool:
        return self.superadmin or self.perfil == "administrador" or chave in self.permissoes

    def pode_no_plano(self, chave: str) -> bool:
        """Como ``pode``, mas também exige que o módulo da permissão esteja no plano contratado (auditoria A08).

        É a mesma regra de ``exigir_permissao``, para código que checa permissão por conta própria
        (ex.: ferramentas do assistente) sem passar pela dependência do FastAPI.
        """
        if not self.pode(chave):
            return False
        modulo = MODULO_POR_PERMISSAO.get(chave.split(".", 1)[0])
        return not modulo or self.superadmin or modulo in self.modulos_plano


# Auditoria A09: Argon2 (64 MiB, 3 passes) e I/O de arquivo síncrono dentro de handlers async bloqueavam o
# event loop do processo da API. Estes helpers rodam a função em thread; o semáforo limita quantas rodam
# ao mesmo tempo para a correção não virar exaustão de memória (cada hash usa ~64 MiB).
LIMITE_CONCORRENCIA_FORA_DO_LOOP = 4
_semaforo_fora_do_loop = asyncio.Semaphore(LIMITE_CONCORRENCIA_FORA_DO_LOOP)


async def fora_do_loop(funcao: Callable, /, *args, **kwargs):
    async with _semaforo_fora_do_loop:
        return await asyncio.to_thread(funcao, *args, **kwargs)


def hash_senha(senha: str) -> str:
    return _password_hasher.hash(senha)


def verificar_senha(hash_atual: str, senha: str) -> bool:
    try:
        return _password_hasher.verify(hash_atual, senha)
    except (VerifyMismatchError, InvalidHashError):
        return False


def consumir_tempo_hash() -> None:
    """Gasta o tempo de um verify de Argon2 sem revelar nada. Chamado no login
    quando o usuário não existe ou está inativo, para que a resposta demore o
    mesmo que a de um usuário real com senha errada (evita enumeração de
    contas pela diferença de tempo de resposta)."""
    try:
        _password_hasher.verify(_HASH_FALSO, "senha-qualquer")
    except (VerifyMismatchError, InvalidHashError):
        pass


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def hash_ip(ip: str | None) -> str | None:
    if not ip:
        return None
    salt = get_settings().audit_ip_salt.encode()
    return hmac.new(salt, ip.encode(), hashlib.sha256).hexdigest()


async def consumir_codigo_recuperacao(session: AsyncSession, usuario: UsuarioOperacoes, hash_codigo: str) -> bool:
    """Consome UM código de recuperação MFA de forma atômica (uso único de verdade).

    Auditoria externa de 13/10/2026 (A07): ler a lista, conferir e regravar sem trava
    deixava duas autenticações simultâneas consumirem o mesmo código. Aqui a linha do
    usuário é travada (SELECT ... FOR UPDATE) e a lista é relida sob a trava: a segunda
    chamada espera a primeira confirmar e já encontra o código removido. O contexto do
    tenant é aplicado antes, porque a política de escrita (RLS) exige. A trava vale até o
    commit de quem chamou (login/conclusão de MFA social). Devolve False se o código não
    existe (mais) na lista.
    """
    await aplicar_contexto_tenant(session, usuario.organizacao_id, superadmin=usuario.superadmin)
    await session.refresh(usuario, attribute_names=["codigos_recuperacao"], with_for_update=True)
    codigos = list(usuario.codigos_recuperacao or [])
    if hash_codigo not in codigos:
        return False
    codigos.remove(hash_codigo)
    usuario.codigos_recuperacao = codigos
    return True


LIMITE_FALHAS_LOGIN = 5
BLOQUEIO_LOGIN = timedelta(minutes=15)


async def registrar_falha_login(session: AsyncSession, modelo: type, registro_id: int, agora: datetime) -> bool:
    """Conta uma falha de login e, na quinta, bloqueia a conta por 15 minutos (auditoria S05).

    Ler, somar em Python e gravar deixava requisições simultâneas perderem tentativas (todas liam o mesmo
    valor) e adiar o bloqueio. Aqui a conta e o bloqueio saem de um único UPDATE, que o banco serializa
    por linha: cada falha é contada uma vez. O UPDATE só atinge contas que NÃO estão bloqueadas, então
    tentativas feitas durante o bloqueio não contam e não o prolongam. Devolve True quando ESTA falha
    bloqueou a conta. O chamador aplica o contexto do tenant antes e confirma a transação.
    """
    novo = modelo.tentativas_falhas + 1
    estoura = novo >= LIMITE_FALHAS_LOGIN
    resultado = await session.execute(
        update(modelo)
        .where(modelo.id == registro_id, or_(modelo.bloqueado_ate.is_(None), modelo.bloqueado_ate <= agora))
        .values(
            tentativas_falhas=case((estoura, 0), else_=novo),
            bloqueado_ate=case((estoura, agora + BLOQUEIO_LOGIN), else_=modelo.bloqueado_ate),
        )
        .returning(modelo.tentativas_falhas)
        .execution_options(synchronize_session=False)
    )
    linha = resultado.first()
    return linha is not None and linha[0] == 0


async def consumir_totp(session: AsyncSession, usuario: UsuarioOperacoes, segredo: str, codigo: str) -> bool:
    """Valida o TOTP e o consome: o mesmo código (ou um mais antigo) não vale uma segunda vez (S04).

    O passo de 30 s aceito fica em ``mfa_ultimo_passo``; só vale passo MAIOR que o último. A linha do
    usuário é travada (SELECT ... FOR UPDATE), então duas validações simultâneas do mesmo código
    disputam a trava e só a primeira passa, mesmo entre processos e endpoints. O contexto do tenant é
    aplicado antes (a política de escrita exige) e o chamador confirma a transação.
    """
    passo = passo_totp(segredo, codigo)
    if passo is None:
        return False
    await aplicar_contexto_tenant(session, usuario.organizacao_id, superadmin=usuario.superadmin)
    await session.refresh(usuario, attribute_names=["mfa_ultimo_passo"], with_for_update=True)
    if (usuario.mfa_ultimo_passo or 0) >= passo:
        return False
    usuario.mfa_ultimo_passo = passo
    return True


def gerar_credenciais_sessao() -> tuple[str, str]:
    return secrets.token_urlsafe(48), secrets.token_urlsafe(32)


def _erro_nao_autenticado(request: Request) -> HTTPException:
    if request.url.path.startswith("/admin"):
        return HTTPException(status_code=303, headers={"Location": "/login"})
    return HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Autenticacao necessaria")


async def obter_usuario_atual(
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> UsuarioAutenticado:
    token = request.cookies.get(SESSION_COOKIE)
    if not token:
        raise _erro_nao_autenticado(request)
    token_hash = hash_token(token)
    await aplicar_contexto_autenticacao(session, "sessao", token_hash)
    stmt = (
        select(SessaoOperacoes)
        .options(selectinload(SessaoOperacoes.usuario).selectinload(UsuarioOperacoes.permissoes))
        .where(SessaoOperacoes.token_hash == token_hash)
    )
    sessao = (await session.execute(stmt)).scalar_one_or_none()
    agora = datetime.now(UTC)
    if sessao is None or sessao.revogada_em is not None or sessao.expira_em <= agora:
        raise _erro_nao_autenticado(request)
    usuario = sessao.usuario
    # RLS: aplica o contexto de tenant ANTES de qualquer escrita (revogacao por
    # inatividade e atualizacao de ultimo_acesso). Sem isso a policy tenant_write
    # de sessoes_operacoes bloqueia o UPDATE -> 0 linhas -> StaleDataError -> 500.
    await aplicar_contexto_tenant(session, usuario.organizacao_id, superadmin=usuario.superadmin)
    if usuario.senha_temporaria_expira_em and usuario.senha_temporaria_expira_em <= agora:
        sessao.revogada_em = agora
        sessao.motivo_revogacao = "senha_temporaria_expirada"
        await session.commit()
        raise _erro_nao_autenticado(request)
    limite_ocioso = agora - timedelta(minutes=get_settings().session_idle_minutes)
    if sessao.ultimo_acesso_em < limite_ocioso:
        sessao.revogada_em = agora
        sessao.motivo_revogacao = "inatividade"
        await session.commit()
        raise _erro_nao_autenticado(request)
    if (sessao.senha_versao or 1) != (usuario.senha_versao or 1):
        # A senha mudou depois que esta sessão foi autenticada (ex.: login que validou a senha antiga e
        # gravou a sessão depois da redefinição) -- a sessão não vale mais (auditoria externa A04).
        sessao.revogada_em = agora
        sessao.motivo_revogacao = "senha_alterada"
        await session.commit()
        raise _erro_nao_autenticado(request)
    if not usuario.ativo or (usuario.bloqueado_ate and usuario.bloqueado_ate > agora):
        raise HTTPException(status_code=403, detail="Usuario bloqueado")
    if usuario.organizacao.status not in {"ativa", "trial"}:
        raise HTTPException(status_code=403, detail="Organizacao suspensa")
    auth = UsuarioAutenticado(
        id=usuario.id,
        nome=usuario.nome,
        usuario=usuario.usuario,
        email=usuario.email,
        departamento=usuario.departamento,
        perfil=usuario.perfil,
        permissoes=permissoes_efetivas(usuario.perfil, (p.chave for p in usuario.permissoes)),
        alterar_senha=usuario.alterar_senha,
        sessao_id=sessao.id,
        csrf_hash=sessao.csrf_hash,
        organizacao_id=usuario.organizacao_id,
        organizacao_slug=usuario.organizacao.slug,
        superadmin=usuario.superadmin,
        mfa_ativo=usuario.mfa_ativo,
        modulos_plano=normalizar_modulos_plano(
            usuario.organizacao.modulos_liberados
            if usuario.organizacao.modulos_liberados is not None
            else usuario.organizacao.plano.modulos
        ),
    )
    # Contexto de tenant ja aplicado acima (antes das escritas); nada a refazer aqui.
    request.state.auth_user = auth
    if (agora - sessao.ultimo_acesso_em).total_seconds() > 60:
        sessao.ultimo_acesso_em = agora
        await session.commit()
    liberados = {
        "/v1/auth/me",
        "/v1/auth/csrf",
        "/v1/auth/logout",
        "/v1/auth/trocar-senha",
        "/alterar-senha",
    }
    if auth.alterar_senha and request.url.path not in liberados:
        if request.url.path.startswith("/admin"):
            raise HTTPException(status_code=303, headers={"Location": "/alterar-senha"})
        raise HTTPException(status_code=403, detail="Troca de senha obrigatoria")
    liberados_mfa = {
        "/v1/auth/me",
        "/v1/auth/csrf",
        "/v1/auth/logout",
        "/v1/auth/mfa/iniciar",
        "/v1/auth/mfa/confirmar",
        "/configurar-mfa",
        # Achado do usuário (22/09/2026): um operador novo com senha
        # provisória (alterar_senha=True) E MFA ainda não ativado ficava
        # em impasse -- o gate acima libera /v1/auth/trocar-senha, mas este gate não,
        # então a troca de senha (pré-requisito pra sequer chegar em
        # /configurar-mfa) era bloqueada com "Configuração de MFA
        # obrigatória" antes de rodar. Trocar a senha tem que vir antes
        # de exigir MFA, nunca o contrário.
        "/v1/auth/trocar-senha",
    }
    # Política de MFA (#320, 31/12/2026): toda conta do painel exige MFA ativo, qualquer que seja o perfil,
    # porque as permissões são concedidas por usuário. O portal do cliente tem autenticação própria.
    if not auth.mfa_ativo and request.url.path not in liberados_mfa:
        if request.url.path.startswith("/admin"):
            raise HTTPException(status_code=303, headers={"Location": "/configurar-mfa"})
        raise HTTPException(status_code=403, detail="Configuracao de MFA obrigatoria")
    return auth


UsuarioAtualDep = Annotated[UsuarioAutenticado, Depends(obter_usuario_atual)]


def limitar_acao_admin(usuario: UsuarioAtualDep) -> None:
    _limitar_acoes.aplicar(f"usuario:{usuario.id}")


AcaoAdminDep = Annotated[None, Depends(limitar_acao_admin)]


def exigir_csrf(request: Request, usuario: UsuarioAutenticado) -> None:
    if request.method in SAFE_METHODS:
        return
    token = request.headers.get("X-CSRF-Token", "")
    if not token or not secrets.compare_digest(hash_token(token), usuario.csrf_hash):
        raise HTTPException(status_code=403, detail="Token CSRF invalido")


def exigir_permissao(chave: str) -> Callable:
    if chave not in CHAVES_PERMISSAO:
        raise ValueError(f"Permissao desconhecida: {chave}")

    async def dependencia(request: Request, usuario: UsuarioAtualDep) -> UsuarioAutenticado:
        exigir_csrf(request, usuario)
        if not usuario.pode(chave):
            raise HTTPException(status_code=403, detail="Acesso nao autorizado")
        modulo = MODULO_POR_PERMISSAO.get(chave.split(".", 1)[0])
        if modulo and not usuario.superadmin and modulo not in usuario.modulos_plano:
            raise HTTPException(status_code=403, detail="Modulo indisponivel no plano contratado")
        if request.method not in SAFE_METHODS:
            _limitar_acoes.aplicar(f"usuario:{usuario.id}")
        return usuario

    return dependencia


def exigir_qualquer_permissao(*chaves: str) -> Callable:
    """Como ``exigir_permissao``, mas libera com QUALQUER uma das chaves.

    Achado 17.2 da auditoria fina do CRM (24/09/2026): Kanban, dashboard e
    série temporal de Leads (``app/api/leads.py``) só respondiam pra quem
    tinha ``leads.view``/``leads.manage`` -- mas essas rotas são consumidas
    também pela tela de CRM (``admin-crm.js``, permissão ``crm.*``) e pelo
    widget de funil da Visão geral (``admin-funil.js``, permissão
    ``dashboard.view``). Um usuário com só uma dessas (ex.: perfil
    "tecnico", que só tem dashboard.view) via a seção correspondente
    simplesmente sumir da tela, sem nenhum aviso -- 403 silencioso.
    """
    for chave in chaves:
        if chave not in CHAVES_PERMISSAO:
            raise ValueError(f"Permissao desconhecida: {chave}")

    async def dependencia(request: Request, usuario: UsuarioAtualDep) -> UsuarioAutenticado:
        exigir_csrf(request, usuario)
        # Achado P2 do Codex (PR #141, 24/09/2026): parar na primeira chave
        # concedida (sem checar o módulo dela) rejeitava quem tinha uma
        # permissão cujo módulo está fora do plano MAS também tinha uma
        # segunda permissão válida com módulo contratado -- ex.: usuário com
        # leads.view + crm.view num tenant só-CRM caía no módulo "leads"
        # desabilitado e nunca chegava a considerar crm.view. Cada chave
        # concedida só é aceita se o módulo dela também estiver liberado.
        sem_modulo_contratado = False
        for chave in chaves:
            if not usuario.pode(chave):
                continue
            modulo = MODULO_POR_PERMISSAO.get(chave.split(".", 1)[0])
            if modulo and not usuario.superadmin and modulo not in usuario.modulos_plano:
                sem_modulo_contratado = True
                continue
            if request.method not in SAFE_METHODS:
                _limitar_acoes.aplicar(f"usuario:{usuario.id}")
            return usuario
        if sem_modulo_contratado:
            raise HTTPException(status_code=403, detail="Modulo indisponivel no plano contratado")
        raise HTTPException(status_code=403, detail="Acesso nao autorizado")

    return dependencia


def criar_sessao(usuario_id: int, request: Request, *, senha_versao: int) -> tuple[SessaoOperacoes, str, str]:
    """Cria a sessão guardando a geração da senha com que a pessoa foi autenticada.

    ``senha_versao`` deve ser lida junto com o hash que foi verificado (mesma consulta): se a senha
    mudar entre a verificação e a criação da sessão, a sessão nasce com a geração antiga e deixa de
    valer na primeira requisição (auditoria externa A04).
    """
    token, csrf = gerar_credenciais_sessao()
    settings = get_settings()
    sessao = SessaoOperacoes(
        usuario_id=usuario_id,
        token_hash=hash_token(token),
        csrf_hash=hash_token(csrf),
        user_agent=request.headers.get("user-agent", "")[:500] or None,
        ip_hash=hash_ip(cliente_ip(request)),
        expira_em=datetime.now(UTC) + timedelta(hours=settings.session_duration_hours),
        senha_versao=senha_versao,
    )
    return sessao, token, csrf


def definir_cookies_sessao(response: Response, token: str, csrf: str, request: Request | None = None) -> None:
    settings = get_settings()
    secure = requisicao_https(request)
    comum = {
        "secure": secure,
        "samesite": "lax",
        "max_age": settings.session_duration_hours * 3600,
        "path": "/",
    }
    response.set_cookie(SESSION_COOKIE, token, httponly=True, **comum)
    response.set_cookie(CSRF_COOKIE, csrf, httponly=False, **comum)
