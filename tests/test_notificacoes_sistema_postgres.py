"""Verifica contenção JSONB, total antes do limite e isolamento sem gravar dados ao final."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from app.api.painel import (
    listar_alertas_rotinas,
    listar_notificacoes,
    marcar_notificacao_lida,
    marcar_notificacao_nao_lida,
    marcar_todas_notificacoes,
    resolver_notificacao_sistema,
)
from app.models import AlertaSistema, EventoAuditoria, Organizacao, PlanoSaas, UsuarioOperacoes
from app.settings import get_settings
from tests.conftest import usuario_teste


@pytest.fixture
async def conexao_notificacoes():
    settings = get_settings()
    if settings.app_env != "test":
        pytest.skip("Requer PostgreSQL migrado em APP_ENV=test")
    engine = create_async_engine(settings.database_url)
    try:
        async with engine.connect() as conexao:
            transacao = await conexao.begin()
            try:
                await conexao.execute(text("SELECT set_config('app.superadmin', 'true', true)"))
                yield conexao
            finally:
                await transacao.rollback()
    finally:
        await engine.dispose()


def _sessao(conexao) -> AsyncSession:
    return AsyncSession(bind=conexao, join_transaction_mode="create_savepoint", expire_on_commit=False)


async def _criar_organizacao(session: AsyncSession) -> int:
    plano_id = (await session.execute(select(PlanoSaas.id).order_by(PlanoSaas.id).limit(1))).scalar_one()
    org = Organizacao(nome="Organização de teste", slug=f"notificacao-teste-{uuid4().hex}", plano_id=plano_id)
    session.add(org)
    await session.flush()
    return org.id


async def _criar_usuario(session: AsyncSession, organizacao_id: int, permissoes: set[str]):
    identificador = f"notificacao-{uuid4().hex}"
    registro = UsuarioOperacoes(
        nome="Usuário de teste",
        usuario=identificador,
        email=f"{identificador}@example.test",
        senha_hash="somente-testes",
        perfil="operador",
        organizacao_id=organizacao_id,
    )
    session.add(registro)
    await session.flush()
    return replace(
        usuario_teste("operador", permissoes | {"dashboard.view"}),
        id=registro.id,
        email=registro.email,
        organizacao_id=organizacao_id,
    )


def _alerta(org_id: int | None, **sobrescrever) -> AlertaSistema:
    campos = {
        "organizacao_id": org_id,
        "codigo": "NOVA_PESQUISA",
        "mensagem": "Notificação sintética",
        "severidade": "aviso",
        "detalhes": {},
    }
    return AlertaSistema(**(campos | sobrescrever))


async def test_sino_conta_todas_as_pendentes_antes_do_limite(conexao_notificacoes) -> None:
    async with _sessao(conexao_notificacoes) as session:
        org = await _criar_organizacao(session)
        outro_org = await _criar_organizacao(session)
        usuario = await _criar_usuario(session, org, {"leads.view"})
        hoje = datetime.now(UTC)
        pendentes = [
            _alerta(org, criado_em=hoje + timedelta(seconds=i), detalhes={"lido_por": [usuario.id * 10]})
            for i in range(53)
        ]
        lida, resolvida, info, fora = (
            _alerta(org, criado_em=hoje + timedelta(minutes=1), detalhes={"lido_por": [usuario.id]}),
            _alerta(org, resolvido_em=hoje),
            _alerta(org, severidade="info"),
            _alerta(outro_org),
        )
        session.add_all([*pendentes, lida, resolvida, info, fora])
        await session.commit()

    async with _sessao(conexao_notificacoes) as session:
        resposta = await listar_alertas_rotinas(session, usuario)
        assert resposta["total"] == 53
        assert [item["id"] for item in resposta["itens"]] == [item.id for item in reversed(pendentes[3:])]

    async with _sessao(conexao_notificacoes) as session:
        central = await listar_notificacoes(session, usuario)
        ids = {item["id"] for item in central["itens"] if item["fonte"] == "sistema"}
        assert lida.id not in ids and resolvida.id not in ids and fora.id not in ids
        assert any(alerta.id in ids for alerta in pendentes)


async def test_leitura_individual_e_em_lote_nao_altera_os_demais_usuarios(conexao_notificacoes) -> None:
    async with _sessao(conexao_notificacoes) as session:
        org = await _criar_organizacao(session)
        primeiro = await _criar_usuario(session, org, {"leads.view"})
        segundo = await _criar_usuario(session, org, {"leads.view"})
        alerta = _alerta(org, detalhes={"origem": "fixture"})
        legado = _alerta(org, resolvido_em=datetime.now(UTC))
        session.add_all([alerta, legado])
        await session.commit()

    async with _sessao(conexao_notificacoes) as session:
        await marcar_notificacao_lida("sistema", alerta.id, session, primeiro)

    async with _sessao(conexao_notificacoes) as session:
        assert (await listar_alertas_rotinas(session, primeiro))["total"] == 0
        assert (await listar_alertas_rotinas(session, segundo))["total"] == 1

    async with _sessao(conexao_notificacoes) as session:
        assert (await marcar_todas_notificacoes(session, segundo, lida=True))["afetadas"] == 1
    async with _sessao(conexao_notificacoes) as session:
        assert (await marcar_todas_notificacoes(session, primeiro, lida=False))["afetadas"] == 1
    async with _sessao(conexao_notificacoes) as session:
        assert (await listar_alertas_rotinas(session, primeiro))["total"] == 1
        assert (await listar_alertas_rotinas(session, segundo))["total"] == 0
        registro = await session.get(AlertaSistema, alerta.id)
        assert registro.resolvido_em is None
        assert registro.detalhes == {"origem": "fixture", "lido_por": [segundo.id]}
        historico = await session.get(AlertaSistema, legado.id)
        assert historico.resolvido_em == legado.resolvido_em
        with pytest.raises(HTTPException) as erro:
            await marcar_notificacao_nao_lida("sistema", legado.id, session, primeiro)
        assert erro.value.status_code == 409


async def test_resolver_autoriza_codigo_e_organizacao_e_nunca_plataforma(conexao_notificacoes) -> None:
    async with _sessao(conexao_notificacoes) as session:
        org = await _criar_organizacao(session)
        outro_org = await _criar_organizacao(session)
        leitor = await _criar_usuario(session, org, {"leads.view"})
        comercial = await _criar_usuario(session, org, {"leads.view", "leads.manage"})
        producao = await _criar_usuario(session, org, {"production.manage", "leads.view"})
        comum, operacional, fora, plataforma, aviso_critico = (
            _alerta(org),
            _alerta(org, codigo="FILA_INDISPONIVEL"),
            _alerta(outro_org),
            _alerta(None, codigo="FILA_INDISPONIVEL"),
            _alerta(org, codigo="AVISO_CRITICO_PENDENTE_123"),
        )
        session.add_all([comum, operacional, fora, plataforma, aviso_critico])
        await session.commit()

    recusas = [
        (leitor, comum),
        (comercial, operacional),
        (producao, fora),
        (producao, plataforma),
        (producao, aviso_critico),
        (replace(producao, modulos_plano=frozenset({"crm"})), operacional),
    ]
    for usuario, item in recusas:
        async with _sessao(conexao_notificacoes) as session:
            with pytest.raises(HTTPException) as erro:
                await resolver_notificacao_sistema(item.id, session, usuario)
            assert erro.value.status_code == 404

    for usuario, item in [(comercial, comum), (comercial, comum), (producao, operacional)]:
        async with _sessao(conexao_notificacoes) as session:
            assert (await resolver_notificacao_sistema(item.id, session, usuario))["resolvida"]

    async with _sessao(conexao_notificacoes) as session:
        central = await listar_notificacoes(session, producao, todas=True)
        itens = {item["id"]: item for item in central["itens"] if item["fonte"] == "sistema"}
        assert itens[comum.id]["lida"] and not itens[comum.id]["pode_resolver"]
        assert itens[operacional.id]["resolvida"] and not itens[operacional.id]["pode_alterar_leitura"]
        assert not itens[plataforma.id]["resolvida"] and not itens[plataforma.id]["pode_resolver"]
        assert not itens[aviso_critico.id]["resolvida"] and not itens[aviso_critico.id]["pode_resolver"]
        assert itens[aviso_critico.id]["pode_alterar_leitura"]
        assert fora.id not in itens

        eventos = await session.scalar(
            select(func.count())
            .select_from(EventoAuditoria)
            .where(
                EventoAuditoria.organizacao_id == org,
                EventoAuditoria.acao == "RESOLVER_ALERTA",
            )
        )
        assert eventos == 2
