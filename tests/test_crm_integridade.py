"""Regressões das correções de integridade do CRM (dezembro/2026)."""

from datetime import UTC, datetime, timedelta
from pathlib import Path

import asyncpg
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.dialects import postgresql

from app.auth import hash_token, obter_usuario_atual
from app.crm import ordem_por_marca
from app.database import get_session
from app.main import app
from app.models import Lead, StatusLead
from tests.conftest import FakeResult, auth_override, sessao_override, usuario_teste
from tests.test_saas_rls_postgres import ADMIN_DSN, _conectar


def _lead(**campos: object) -> Lead:
    base = dict(
        id=9,
        organizacao_id=1,
        nome="Fulano",
        email="fulano@example.com",
        telefone="11999998888",
        marca="ACME",
        origem="processo",
        aceite_marketing=False,
        responsavel_id=3,
        proxima_acao_em=datetime.now(UTC),
    )
    base.update(campos)
    lead = Lead(**base)
    lead.atualizado_em = datetime.now(UTC)
    return lead


@pytest.mark.parametrize(
    ("status", "fase", "etapa", "esperado"),
    [
        (StatusLead.DESCARTADO, "qualificado", "qualificado", StatusLead.QUALIFICADO),
        (StatusLead.DESCARTADO, "qualificado", "proposta_aceita", StatusLead.PROPOSTA_ENVIADA),
        (StatusLead.DESCARTADO, "contato_inicial", "primeiro_contato", StatusLead.NOVO),
        (StatusLead.CONVERTIDO, "ganho", "aguardando_pagamento", StatusLead.PROPOSTA_ENVIADA),
    ],
)
def test_reabrir_pelo_kanban_limpa_o_desfecho(status, fase, etapa, esperado) -> None:
    lead = _lead(status=status, fase=fase, resultado="perdido", motivo_perda="preco")
    app.dependency_overrides[get_session] = sessao_override(FakeResult(scalar=lead))
    usuario = usuario_teste()
    object.__setattr__(usuario, "csrf_hash", hash_token("csrf-teste"))
    app.dependency_overrides[obter_usuario_atual] = auth_override(usuario)

    resposta = TestClient(app).post(
        "/v1/admin/leads/9/kanban", json={"etapa": etapa}, headers={"X-CSRF-Token": "csrf-teste"}
    )

    assert resposta.status_code == 200, resposta.text
    assert lead.status == esperado
    assert lead.resultado is None
    assert lead.motivo_perda is None
    assert resposta.json()["etapa"] != "perdidos"


def test_sla_do_kanban_conta_da_entrada_na_fase_e_nao_da_ultima_edicao() -> None:
    lead = _lead(status=StatusLead.QUALIFICADO, fase="qualificado")
    entrou = datetime.now(UTC) - timedelta(hours=30)
    app.dependency_overrides[get_session] = sessao_override(FakeResult(itens=[lead]), FakeResult(itens=[(9, entrou)]))
    app.dependency_overrides[obter_usuario_atual] = auth_override(usuario_teste())

    corpo = TestClient(app).get("/v1/admin/leads-kanban").json()

    assert corpo["cards"][0]["atrasado"] is True
    assert corpo["truncado"] is False


def test_busca_prioriza_a_oportunidade_da_mesma_marca() -> None:
    consulta = select(Lead.id).order_by(*ordem_por_marca("  Acme "))
    sql = str(consulta.compile(dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}))
    assert "lower(trim(leads.marca)) = 'acme'" in sql
    assert ordem_por_marca("") == []


def test_formulario_limpo_nao_apaga_dados_nem_converte_horario_para_utc() -> None:
    script = Path("app/web/static/lead-dialog.js").read_text(encoding="utf-8")
    # O formulário é limpo após salvar, mas o vazio resultante não pode apagar o gravado.
    assert 'form.dataset.limpo = "1"' in script
    assert "delete payload[campo]" in script
    assert "new Date(lead.proxima_acao_em).toISOString()" not in script


@pytest.mark.asyncio
async def test_banco_aceita_o_mesmo_email_em_duas_oportunidades() -> None:
    admin = await _conectar(ADMIN_DSN)
    transacao = admin.transaction()
    await transacao.start()
    try:
        org_id = await admin.fetchval("SELECT id FROM organizacoes ORDER BY id LIMIT 1")
        if org_id is None:
            pytest.skip("Base sem organização")
        inserir = (
            "INSERT INTO leads (organizacao_id, nome, email, telefone, marca, status, aceite_privacidade) "
            "VALUES ($1, 'Teste', $2, '11999999999', $3, 'novo', true)"
        )
        for email in ("repetido@example.test", ""):
            await admin.execute(inserir, org_id, email, "Marca A")
            await admin.execute(inserir, org_id, email, "Marca B")
    except asyncpg.UniqueViolationError:  # pragma: no cover - só se a migração não rodou
        pytest.fail("e-mail de lead ativo voltou a ser único")
    finally:
        await transacao.rollback()
        await admin.close()


def test_portal_recusa_segunda_conta_com_o_mesmo_email() -> None:
    lead = _lead()
    app.dependency_overrides[get_session] = sessao_override(FakeResult(scalar=lead), FakeResult(scalar=None), FakeResult(scalar=4))
    usuario = usuario_teste()
    object.__setattr__(usuario, "csrf_hash", hash_token("csrf-teste"))
    app.dependency_overrides[obter_usuario_atual] = auth_override(usuario)
    lead.responsavel_id = usuario.id

    resposta = TestClient(app).post("/v1/admin/leads/9/portal-acesso", headers={"X-CSRF-Token": "csrf-teste"})

    assert resposta.status_code == 409, resposta.text
    assert "#4" in resposta.json()["detail"]
