"""Apoio à matriz de isolamento (#319): transação descartável, sessões reais e rotas.

Tudo acontece dentro de UMA transação que é desfeita no fim -- os commits da
aplicação viram savepoints, então nada fica no banco. A aplicação roda como
inpi_app (SET ROLE), ou seja, com o RLS valendo como em produção.
"""

from __future__ import annotations

import os
import re
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import httpx
import pytest
import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncSession, async_sessionmaker, create_async_engine

from app.auth import CSRF_COOKIE, MODULO_POR_PERMISSAO, SESSION_COOKIE, hash_token
from app.database import Base, get_session
from app.main import app
from app.permissions import PERFIS
from app.ratelimit import limpar_todos
from tests.isolamento_cenario import Cenario, semear, tabelas_por_organizacao

ADMIN_DSN = os.getenv("TEST_ADMIN_DATABASE_URL", "postgresql://inpi:inpi@localhost:5432/inpi")
METODOS = ("get", "post", "put", "patch", "delete")


class Mundo:
    def __init__(self, conn: AsyncConnection, cenario: Cenario) -> None:
        self.conn = conn
        self.cenario = cenario

    async def como_dono(self) -> None:
        """Volta ao superusuário (ignora RLS) para preparar ou conferir dados."""
        await self.conn.execute(sa.text("RESET ROLE"))

    async def como_aplicacao(self) -> None:
        await self.conn.execute(sa.text("SET ROLE inpi_app"))
        await self.limpar_contexto()

    async def limpar_contexto(self) -> None:
        # Uma requisição não pode herdar o tenant deixado pela anterior.
        await self.conn.execute(
            sa.text(
                "SELECT set_config(n, '', true) FROM unnest(array['app.organizacao_id', 'app.superadmin', "
                "'app.auth_scope', 'app.auth_value', 'app.auth_aux']) AS n"
            )
        )

    async def retrato(self, tenant: str) -> dict[str, list[str]]:
        """Conteúdo de todas as linhas da organização, para provar que nada mudou."""
        await self.como_dono()
        org = self.cenario.org(tenant)
        foto = {}
        for nome in tabelas_por_organizacao():
            resultado = await self.conn.execute(
                sa.text(f"SELECT row_to_json(t)::text FROM {nome} t WHERE organizacao_id = :org ORDER BY 1"),
                {"org": org},
            )
            foto[nome] = list(resultado.scalars())
        await self.como_aplicacao()
        return foto


async def _criar_sessoes(conn: AsyncConnection, cenario: Cenario, tenant: str) -> None:
    agora = datetime.now(UTC)
    usuario = cenario.linhas[tenant]["usuarios_operacoes"]
    cliente = cenario.linhas[tenant]["clientes_portal"]
    token, csrf = uuid4().hex, uuid4().hex
    await conn.execute(
        Base.metadata.tables["sessoes_operacoes"]
        .insert()
        .values(
            usuario_id=usuario["id"],
            token_hash=hash_token(token),
            csrf_hash=hash_token(csrf),
            expira_em=agora + timedelta(hours=1),
            ultimo_acesso_em=agora,
            senha_versao=usuario.get("senha_versao") or 1,
        )
    )
    portal_token, portal_csrf = uuid4().hex, uuid4().hex
    await conn.execute(
        Base.metadata.tables["sessoes_clientes_portal"]
        .insert()
        .values(
            cliente_id=cliente["id"],
            token_hash=hash_token(portal_token),
            csrf_hash=hash_token(portal_csrf),
            senha_versao_no_login=cliente.get("senha_alterada_em"),
            expira_em=agora + timedelta(hours=1),
        )
    )
    cenario.linhas[tenant]["_sessao"] = {"token": token, "csrf": csrf}
    cenario.linhas[tenant]["_portal"] = {"token": portal_token, "csrf": portal_csrf}


async def definir_perfil(mundo: Mundo, perfil: str) -> None:
    """Troca o perfil do usuário da A e concede as permissões padrão dele.

    As permissões ficam gravadas por usuário: mudar só o nome do perfil deixaria a varredura sem acesso a
    quase nada, passando sem testar coisa alguma.
    """
    usuario_id = mundo.cenario.linhas["a"]["usuarios_operacoes"]["id"]
    chaves = sorted(PERFIS[perfil])
    await mundo.como_dono()
    await mundo.conn.execute(
        sa.text("UPDATE usuarios_operacoes SET perfil = :perfil WHERE id = :id"),
        {"perfil": perfil, "id": usuario_id},
    )
    # As migrações não gravam o catálogo inteiro; o que faltar entra aqui (e sai no rollback).
    await mundo.conn.execute(
        sa.text(
            "INSERT INTO permissoes_operacoes (chave, modulo, nome, descricao, ordem) "
            "SELECT chave, split_part(chave, '.', 1), chave, chave, 0 FROM unnest(CAST(:chaves AS text[])) AS chave "
            "ON CONFLICT (chave) DO NOTHING"
        ),
        {"chaves": chaves},
    )
    await mundo.conn.execute(sa.text("DELETE FROM usuario_permissoes WHERE usuario_id = :id"), {"id": usuario_id})
    concedidas = await mundo.conn.execute(
        sa.text(
            "INSERT INTO usuario_permissoes (usuario_id, permissao_id) "
            "SELECT :id, id FROM permissoes_operacoes WHERE chave = ANY(:chaves)"
        ),
        {"id": usuario_id, "chaves": chaves},
    )
    assert concedidas.rowcount == len(chaves), f"{perfil}: {concedidas.rowcount} de {len(chaves)} permissões no banco"
    await mundo.como_aplicacao()


@asynccontextmanager
async def mundo_isolado(monkeypatch: pytest.MonkeyPatch):
    engine = create_async_engine(ADMIN_DSN.replace("postgresql://", "postgresql+asyncpg://"))
    try:
        conn = await engine.connect()
    except (OSError, sa.exc.DBAPIError) as erro:
        await engine.dispose()
        pytest.skip(f"PostgreSQL real indisponivel: {type(erro).__name__}")
    transacao = await conn.begin()
    try:
        cenario = await semear(conn)
        assert not cenario.falhas, f"cenário incompleto: {cenario.falhas}"
        for tenant in ("a", "b"):
            await conn.execute(
                sa.text(
                    "UPDATE organizacoes SET status = 'ativa', modulos_liberados = CAST(:m AS json) WHERE id = :id"
                ),
                {"m": _json_lista(sorted(set(MODULO_POR_PERMISSAO.values()))), "id": cenario.org(tenant)},
            )
            await conn.execute(
                sa.text(
                    "UPDATE usuarios_operacoes SET perfil = 'administrador', ativo = true, superadmin = false, "
                    "mfa_ativo = true, alterar_senha = false, bloqueado_ate = NULL, "
                    "senha_temporaria_expira_em = NULL WHERE organizacao_id = :id"
                ),
                {"id": cenario.org(tenant)},
            )
            await conn.execute(
                sa.text(
                    "UPDATE clientes_portal SET ativo = true, bloqueado_em = NULL WHERE organizacao_id = :id"
                ),
                {"id": cenario.org(tenant)},
            )
            await _criar_sessoes(conn, cenario, tenant)

        fabrica = async_sessionmaker(
            bind=conn, class_=AsyncSession, expire_on_commit=False, join_transaction_mode="create_savepoint"
        )
        mundo = Mundo(conn, cenario)

        async def sessao_de_teste():
            async with fabrica() as session:
                yield session

        # Quem abre sessão própria (portal, feature flags, auditoria) também fica na transação.
        for modulo in ("app.database", "app.api.portal_cliente", "app.feature_flags", "app.observability", "app.worker"):
            monkeypatch.setattr(f"{modulo}.session_factory", fabrica)
        app.dependency_overrides[get_session] = sessao_de_teste
        try:
            await mundo.como_aplicacao()
            yield mundo
        finally:
            app.dependency_overrides.pop(get_session, None)
    finally:
        await transacao.rollback()
        await conn.close()
        await engine.dispose()


def _json_lista(itens: list[str]) -> str:
    return "[" + ",".join(f'"{item}"' for item in itens) + "]"


# --- rotas -----------------------------------------------------------------

# parâmetro da URL -> tabela. Quando o mesmo nome serve a rotas diferentes, a
# chave é (parâmetro, trecho do caminho) e tem prioridade.
PARAMETROS = {
    "lead_id": "leads",
    "pesquisa_id": "pesquisas_marca",
    "organizacao_id": "organizacoes",
    "proposta_id": "propostas_comerciais",
    "prospect_id": "prospects",
    "primario_id": "prospects",
    "prazo_id": "prazos_juridicos",
    "chamado_id": "chamados_suporte",
    "ativo_id": "ativos_pi",
    "campanha_id": "campanhas_prospeccao",
    "monitorado_id": "processos_monitorados",
    "usuario_id": "usuarios_operacoes",
    "operador_id": "usuarios_operacoes",
    "material_id": "materiais_marca_clientes",
    "colidencia_id": "colidencias_vigilancia",
    "empresa_id": "empresas_crm",
    "lancamento_id": "lancamentos_financeiros",
    "parcela_id": "parcelas_financeiras",
    "arquivo_id": "arquivos_clientes_portal",
    "aviso_id": "avisos_versao",
    "modelo_id": "modelos_ranking_busca",
    "apontamento_id": "apontamentos_horas",
    "contato_id": "contatos",
    "cadencia_id": "cadencias",
    "politica_id": "politicas_privacidade",
    "transacao_id": "transacoes_bancarias",
    "consentimento_id": "consentimentos_canal",
    "mensagem_id": "mensagens_saida",
    "supressao_id": "supressoes_prospeccao",
    "guia_id": "guias_inpi",
    "cliente_id": "clientes_portal",
    "pre_cadastro_id": "pre_cadastros_processo",
    "notificacao_id": "notificacoes_juridicas",
    "explicacao_id": "explicacoes_analise_marca",
    "lembrete_id": "lembretes_crm",
    "forma_id": "formas_pagamento_financeiras",
    "categoria_id": "categorias_financeiras",
    "comissao_id": "comissoes_financeiras",
    "credencial_id": "credenciais_integracao",
    "dominio_id": "dominios_organizacao",
    "nota_id": "notas_fiscais_servico",
    "sugestao_id": "sugestoes_ia_lead",
    "qualificacao_id": "qualificacoes_ia_lead",
    "problema_id": "problemas_versoes_sistema",
    "projeto_id": "projetos_busca_marca",
    ("documento_id", "/leads/"): "documentos_lead",
    ("documento_id", "/portal/"): "documentos_lead",
    ("documento_id", "/juridico/"): "documentos_entrega_juridico",
    ("item_id", "checklist-fase"): "checklist_fase_lead",
    ("item_id", "juridico/checklist"): "itens_checklist_prazo",
    ("item_id", "/notificacoes/"): "alertas_sistema",
    ("conta_id", "/financeiro/contas/"): "contas_financeiras",
    ("solicitacao_id", "exclusoes-pesquisas"): "solicitacoes_exclusao_pesquisa",
    ("solicitacao_id", "exclusoes-leads"): "solicitacoes_exclusao_lead",
    ("solicitacao_id", "privacidade"): "solicitacoes_privacidade",
}

# Parâmetros que não apontam para um registro de uma organização: catálogos
# globais, nomes de fonte/adaptador/chave.
NAO_TENANT = {
    "codigo", "tipo", "provedor", "fonte", "chave", "adaptador", "numero", "job_id", "processo_id", "plano_id",
    "versao_id", "afinidade_id", "avaliacao_id", "rotulo_id", "previsao_id",
}  # fmt: skip


# (parâmetro, trecho do caminho) que apontam para catálogo global ou para um item
# guardado dentro da própria organização -- não há registro de outra para alcançar.
NAO_TENANT_NO_CAMINHO = (
    ("item_id", "scripts-atendimento"),
    ("item_id", "retribuicoes"),
    ("execucao_id", "rpi/sincronizacoes"),
    ("execucao_id", "importar-cnpj-rfb"),
)


def eh_de_organizacao(nome: str, caminho: str) -> bool:
    return nome not in NAO_TENANT and not any(nome == n and t in caminho for n, t in NAO_TENANT_NO_CAMINHO)


def tabela_do_parametro(nome: str, caminho: str) -> str | None:
    for chave, tabela in PARAMETROS.items():
        if isinstance(chave, tuple) and chave[0] == nome and chave[1] in caminho:
            return tabela
    return PARAMETROS.get(nome)


def operacoes():
    for caminho, itens in app.openapi()["paths"].items():
        for metodo, operacao in itens.items():
            if metodo in METODOS:
                yield metodo, caminho, operacao


def _exemplo(esquema: dict, componentes: dict, profundidade: int = 0):
    if "$ref" in esquema:
        return _exemplo(componentes[esquema["$ref"].rsplit("/", 1)[-1]], componentes, profundidade + 1)
    for chave in ("anyOf", "oneOf", "allOf"):
        if chave in esquema:
            opcoes = [o for o in esquema[chave] if o.get("type") != "null"]
            return _exemplo(opcoes[0], componentes, profundidade) if opcoes else None
    if "enum" in esquema:
        return esquema["enum"][0]
    if "const" in esquema:
        return esquema["const"]
    tipo = esquema.get("type")
    if tipo == "object" or "properties" in esquema:
        if profundidade > 4:
            return {}
        obrigatorios = esquema.get("required", [])
        return {
            nome: _exemplo(sub, componentes, profundidade + 1)
            for nome, sub in esquema.get("properties", {}).items()
            if nome in obrigatorios
        }
    if tipo == "array":
        quantidade = esquema.get("minItems", 0)
        return [_exemplo(esquema.get("items", {}), componentes, profundidade + 1) for _ in range(quantidade)]
    if tipo == "boolean":
        return True
    if tipo in ("integer", "number"):
        return esquema.get("minimum", esquema.get("exclusiveMinimum", 0) + 1)
    formato = esquema.get("format")
    if formato == "date":
        return "2027-01-15"
    if formato == "date-time":
        return "2027-01-15T12:00:00Z"
    if formato == "email":
        return "teste.isolamento@example.com"
    padrao = esquema.get("pattern", "")
    opcoes = re.match(r"^\^\(([\w-]+)(\|[\w-]+)*\)\$$", padrao)
    if opcoes:
        return opcoes.group(1)
    return "a" * max(esquema.get("minLength", 12), 1)


def corpo_de_exemplo(operacao: dict) -> dict | None:
    conteudo = operacao.get("requestBody", {}).get("content", {})
    componentes = app.openapi().get("components", {}).get("schemas", {})
    if "application/json" in conteudo:
        return {"json": _exemplo(conteudo["application/json"].get("schema", {}), componentes)}
    if "multipart/form-data" in conteudo:
        return {"files": {"arquivo": ("teste.pdf", b"%PDF-1.4 teste", "application/pdf")}}
    return None


@asynccontextmanager
async def cliente_http(mundo: Mundo, *, portal: bool = False):
    sessao = mundo.cenario.linhas["a"]["_portal" if portal else "_sessao"]
    cookies = (
        {"zr_client_session": sessao["token"], "zr_portal_csrf": sessao["csrf"]}
        if portal
        else {SESSION_COOKIE: sessao["token"], CSRF_COOKIE: sessao["csrf"]}
    )
    transporte = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    async with httpx.AsyncClient(
        transport=transporte, base_url="http://testserver", cookies=cookies, headers={"X-CSRF-Token": sessao["csrf"]}
    ) as cliente:
        yield cliente


async def chamar(mundo: Mundo, cliente: httpx.AsyncClient, metodo: str, url: str, **kwargs) -> httpx.Response:
    limpar_todos()
    await mundo.limpar_contexto()
    return await cliente.request(metodo.upper(), url, **kwargs)
