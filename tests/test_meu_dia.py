"""Fila "Meu dia" (redesenho do CRM, fase 1)."""

from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from app.api.leads import LOTE_IDS, _entradas_na_fase
from app.api.meu_dia import _classificar
from app.auth import obter_usuario_atual
from app.database import get_session
from app.main import app
from app.models import Lead, LembreteCRM, StatusLead
from tests.conftest import FakeResult, FakeSession, auth_override, sessao_override, usuario_teste

AGORA = datetime(2026, 12, 21, 12, tzinfo=UTC)
FIM = AGORA + timedelta(hours=14)


def _lead(**campos: object) -> Lead:
    base = dict(id=1, organizacao_id=1, nome="Fulano", marca="ACME", status=StatusLead.NOVO, fase="contato_inicial")
    base.update(campos)
    lead = Lead(**base)
    lead.atualizado_em = datetime.now(UTC)
    return lead


def test_lembrete_vencido_vai_para_atrasados_e_junta_os_motivos() -> None:
    lembrete = LembreteCRM(titulo="Ligar", lembrar_em=AGORA - timedelta(days=2))
    grupo, motivos, prazo = _classificar(
        _lead(proxima_acao_em=AGORA + timedelta(hours=1)), [lembrete], True, AGORA, FIM
    )
    assert grupo == "atrasados"
    assert prazo == AGORA - timedelta(days=2)
    assert motivos == ["Lembrete vencido: Ligar", "Próxima ação para hoje", "Fora do prazo da etapa"]


def test_acao_futura_dentro_do_prazo_nao_entra_na_fila() -> None:
    assert _classificar(_lead(proxima_acao_em=AGORA + timedelta(days=3)), [], False, AGORA, FIM) is None


def test_sem_proxima_acao_vai_para_parados_e_encerrada_so_entra_por_lembrete() -> None:
    assert _classificar(_lead(), [], False, AGORA, FIM)[0] == "parados"
    ganho = _lead(status=StatusLead.CONVERTIDO)
    assert _classificar(ganho, [], True, AGORA, FIM) is None
    lembrete = LembreteCRM(titulo="Protocolar", lembrar_em=AGORA + timedelta(hours=2))
    assert _classificar(ganho, [lembrete], True, AGORA, FIM)[0] == "hoje"


def test_endpoint_agrupa_uma_linha_por_lead() -> None:
    lead = _lead(proxima_acao_em=datetime.now(UTC) - timedelta(days=1))
    lembrete = LembreteCRM(id=7, lead_id=1, titulo="Ligar", lembrar_em=datetime.now(UTC) - timedelta(days=3))
    app.dependency_overrides[get_session] = sessao_override(FakeResult(itens=[lembrete]), FakeResult(itens=[lead]))
    app.dependency_overrides[obter_usuario_atual] = auth_override(usuario_teste())

    corpo = TestClient(app).get("/v1/admin/meu-dia").json()

    assert corpo["totais"] == {"atrasados": 1, "hoje": 0, "parados": 0}
    assert corpo["grupos"]["atrasados"][0]["lembretes"] == [7]


def test_pagina_e_menu() -> None:
    app.dependency_overrides[obter_usuario_atual] = auth_override(usuario_teste())
    cliente = TestClient(app)
    assert "admin-meu-dia.js?v=" in cliente.get("/admin/meu-dia").text
    assert 'href: "/admin/meu-dia"' in cliente.get("/static/admin-shell.js").text


@pytest.mark.asyncio
async def test_historico_de_fase_e_consultado_em_lotes() -> None:
    leads = [_lead(id=numero) for numero in range(1, LOTE_IDS * 2 + 2)]
    ultimo = leads[-1].id
    session = FakeSession([FakeResult(), FakeResult(), FakeResult(itens=[(ultimo, AGORA)])])

    entradas = await _entradas_na_fase(session, 1, leads)

    assert len(session.executados) == 3
    assert entradas == {ultimo: AGORA}
