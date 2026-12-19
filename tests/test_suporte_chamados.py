from datetime import UTC, datetime, timedelta

import pytest
from fastapi import HTTPException
from starlette.requests import Request

from app.api import suporte
from app.api.suporte import (
    ChamadoAdminInput,
    ChamadoPortalInput,
    ChamadoUpdate,
    RespostaAdminInput,
    RespostaInput,
    abrir_chamado_admin,
    abrir_chamado_portal,
    atualizar_chamado_admin,
    calcular_prazo,
    chamado_vencido,
    detalhar_chamado_portal,
    listar_chamados_portal,
    numero_chamado,
    responder_chamado_admin,
    responder_chamado_portal,
)
from app.models import ChamadoSuporte, ClientePortal, Lead, RespostaChamadoSuporte
from tests.conftest import FakeResult, FakeSession, usuario_teste


def _request() -> Request:
    return Request({"type": "http", "method": "POST", "headers": [], "client": ("127.0.0.1", 1), "path": "/"})


def _cliente() -> ClientePortal:
    return ClientePortal(id=7, organizacao_id=1, lead_id=10, processo_id=None, email="c@x.com", nome="C")


def _chamado(**kw) -> ChamadoSuporte:
    base = dict(
        id=5, organizacao_id=1, sequencia=3, lead_id=10, assunto="Ajuda", categoria="duvida",
        prioridade="normal", status="aberto", origem="portal", criado_em=datetime.now(UTC),
        atualizado_em=datetime.now(UTC), prazo_resposta_em=datetime.now(UTC) + timedelta(hours=5),
    )
    base.update(kw)
    return ChamadoSuporte(**base)


def test_numero_e_sla():
    assert numero_chamado(42) == "CH-000042"
    base = datetime(2026, 1, 1, tzinfo=UTC)
    assert calcular_prazo("urgente", base) == base + timedelta(hours=4)
    assert calcular_prazo("baixa", base) == base + timedelta(hours=72)
    assert calcular_prazo("desconhecida", base) == base + timedelta(hours=24)


def test_chamado_vencido_regras():
    passado = datetime.now(UTC) - timedelta(hours=1)
    assert chamado_vencido(_chamado(prazo_resposta_em=passado)) is True
    assert chamado_vencido(_chamado(prazo_resposta_em=passado, primeira_resposta_em=datetime.now(UTC))) is False
    assert chamado_vencido(_chamado(prazo_resposta_em=passado, status="resolvido")) is False
    assert chamado_vencido(_chamado()) is False


@pytest.mark.asyncio
async def test_portal_abre_chamado_com_sequencia_e_mensagem_inicial():
    lead = Lead(id=10, organizacao_id=1, responsavel_id=4)
    session = FakeSession([FakeResult(scalar=lead), FakeResult(scalar=8)])
    resultado = await abrir_chamado_portal(
        ChamadoPortalInput(assunto="Preciso de ajuda", mensagem="Não acho meu documento"),
        _request(), _cliente(), session,
    )
    assert resultado["numero"] == "CH-000009"
    chamado = next(o for o in session.adicionados if isinstance(o, ChamadoSuporte))
    assert chamado.sequencia == 9 and chamado.responsavel_id == 4 and chamado.origem == "portal"
    assert chamado.prazo_resposta_em is not None
    resposta = next(o for o in session.adicionados if isinstance(o, RespostaChamadoSuporte))
    assert resposta.autor_tipo == "cliente" and not resposta.interna
    assert session.commits == 1


@pytest.mark.asyncio
async def test_portal_nao_acessa_chamado_de_outro_cliente():
    outro = _chamado(lead_id=99)
    with pytest.raises(HTTPException) as erro:
        await detalhar_chamado_portal(5, _cliente(), FakeSession([FakeResult(scalar=outro)]))
    assert erro.value.status_code == 404


@pytest.mark.asyncio
async def test_portal_detalhe_nao_expoe_campos_internos():
    chamado = _chamado()
    resposta = RespostaChamadoSuporte(id=1, autor_tipo="operador", autor_id=3, mensagem="ok", interna=False, criado_em=datetime.now(UTC))
    dados = await detalhar_chamado_portal(5, _cliente(), FakeSession([FakeResult(scalar=chamado), FakeResult(itens=[resposta])]))
    assert "responsavel_id" not in dados and "sla_vencido" not in dados
    assert "interna" not in dados["respostas"][0] and "autor_id" not in dados["respostas"][0]


@pytest.mark.asyncio
async def test_portal_resposta_reabre_chamado_aguardando():
    chamado = _chamado(status="aguardando_cliente")
    session = FakeSession([FakeResult(scalar=chamado)])
    resultado = await responder_chamado_portal(5, RespostaInput(mensagem="segue"), _request(), _cliente(), session)
    assert resultado["status"] == "aberto" and chamado.status == "aberto"


@pytest.mark.asyncio
async def test_portal_nao_responde_chamado_fechado():
    with pytest.raises(HTTPException) as erro:
        await responder_chamado_portal(
            5, RespostaInput(mensagem="oi"), _request(), _cliente(), FakeSession([FakeResult(scalar=_chamado(status="fechado"))])
        )
    assert erro.value.status_code == 409


@pytest.mark.asyncio
async def test_admin_resposta_publica_marca_primeira_resposta_e_aguarda_cliente():
    chamado = _chamado()
    session = FakeSession([FakeResult(scalar=chamado)])
    await responder_chamado_admin(5, RespostaAdminInput(mensagem="Resolvido?"), _request(), session, usuario_teste())
    assert chamado.primeira_resposta_em is not None
    assert chamado.status == "aguardando_cliente"
    assert chamado.responsavel_id == 1


@pytest.mark.asyncio
async def test_admin_nota_interna_nao_conta_como_resposta():
    chamado = _chamado()
    session = FakeSession([FakeResult(scalar=chamado)])
    await responder_chamado_admin(5, RespostaAdminInput(mensagem="obs", interna=True), _request(), session, usuario_teste())
    assert chamado.primeira_resposta_em is None and chamado.status == "aberto"
    assert next(o for o in session.adicionados if isinstance(o, RespostaChamadoSuporte)).interna is True


@pytest.mark.asyncio
async def test_admin_atualiza_status_prioridade_e_recalcula_sla():
    chamado = _chamado()
    session = FakeSession([FakeResult(scalar=chamado)])
    await atualizar_chamado_admin(5, ChamadoUpdate(prioridade="urgente", status="resolvido"), _request(), session, usuario_teste())
    assert chamado.prioridade == "urgente"
    assert chamado.prazo_resposta_em == chamado.criado_em + timedelta(hours=4)
    assert chamado.status == "resolvido" and chamado.resolvido_em is not None


@pytest.mark.asyncio
async def test_admin_atualizacao_vazia_e_rejeitada():
    with pytest.raises(HTTPException) as erro:
        await atualizar_chamado_admin(5, ChamadoUpdate(), _request(), FakeSession([FakeResult(scalar=_chamado())]), usuario_teste())
    assert erro.value.status_code == 422


@pytest.mark.asyncio
async def test_admin_chamado_de_outra_org_nao_encontrado():
    with pytest.raises(HTTPException) as erro:
        await responder_chamado_admin(5, RespostaAdminInput(mensagem="x"), _request(), FakeSession([FakeResult(scalar=None)]), usuario_teste())
    assert erro.value.status_code == 404


@pytest.mark.asyncio
async def test_admin_abre_chamado_conta_primeiro_atendimento():
    lead = Lead(id=10, organizacao_id=1, responsavel_id=None)
    session = FakeSession([FakeResult(scalar=lead), FakeResult(scalar=None), FakeResult(scalar=0)])
    resultado = await abrir_chamado_admin(
        ChamadoAdminInput(lead_id=10, assunto="Contato ativo", mensagem="Olá, tudo bem?", prioridade="alta"),
        _request(), session, usuario_teste(),
    )
    chamado = next(o for o in session.adicionados if isinstance(o, ChamadoSuporte))
    assert resultado["numero"] == "CH-000001" and chamado.origem == "admin"
    assert chamado.primeira_resposta_em is not None and chamado.responsavel_id == 1
    # Definido no Python: o UPDATE não pode deixar o atributo para o banco.
    assert chamado.atualizado_em is not None


@pytest.mark.asyncio
async def test_listagem_portal_nao_traz_dados_de_gestao():
    itens = [_chamado()]
    dados = await listar_chamados_portal(_cliente(), FakeSession([FakeResult(itens=itens)]))
    assert dados["chamados"][0]["numero"] == "CH-000003"
    assert "responsavel_id" not in dados["chamados"][0]


def test_rotas_registradas():
    caminhos = {r.path for r in suporte.router.routes}
    assert "/v1/portal/chamados" in caminhos and "/v1/admin/chamados/indicadores" in caminhos
