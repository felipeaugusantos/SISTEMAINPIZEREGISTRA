"""Contas financeiras: cálculo do saldo, extrato, validações e uso pelo fluxo de caixa."""

from datetime import date
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

import app.api.financeiro.fluxo_caixa as fluxo
from app.api.financeiro.contas import AjusteCreate, ContaCreate, calcular_saldos, montar_extrato
from app.auth import hash_token, obter_usuario_atual
from app.database import get_session
from app.main import app
from app.models import ContaFinanceira
from tests.conftest import FakeResult, auth_override, sessao_override, usuario_teste

D = Decimal


def _conta(id: int, saldo: str, desde: date) -> ContaFinanceira:
    return ContaFinanceira(
        id=id,
        organizacao_id=1,
        nome=f"Conta {id}",
        tipo="corrente",
        saldo_inicial=D(saldo),
        data_saldo_inicial=desde,
        ativa=True,
        criado_por="t",
    )


def test_saldo_soma_baixas_e_movimentos_ao_saldo_inicial() -> None:
    contas = [_conta(1, "1000", date(2026, 10, 1)), _conta(2, "200.50", date(2026, 10, 1))]
    saldos = calcular_saldos(contas, {1: D("200"), 2: D("-50.25")}, {1: D("-400"), 2: D("400")}, date(2026, 10, 31))
    assert saldos == {1: D("800"), 2: D("550.25")}
    # a transferência não muda o total das contas
    assert sum(saldos.values()) == D("1000") + D("200.50") + D("200") - D("50.25")


def test_conta_que_ainda_nao_comecou_vale_zero() -> None:
    contas = [_conta(1, "1000", date(2026, 10, 15))]
    assert calcular_saldos(contas, {1: D("5")}, {}, date(2026, 10, 14)) == {1: D("0")}
    assert calcular_saldos(contas, {}, {}, date(2026, 10, 15)) == {1: D("1000")}


def test_extrato_ordena_acumula_e_totaliza() -> None:
    itens = [
        {
            "origem": "movimento",
            "id": 9,
            "data": date(2026, 10, 12),
            "tipo": "ajuste",
            "descricao": "ajuste",
            "valor": D("-50"),
        },
        {
            "origem": "baixa",
            "id": 3,
            "data": date(2026, 10, 12),
            "tipo": "pagamento",
            "descricao": "luz",
            "valor": D("-300"),
        },
        {
            "origem": "baixa",
            "id": 1,
            "data": date(2026, 10, 10),
            "tipo": "recebimento",
            "descricao": "honorário",
            "valor": D("500"),
        },
    ]
    extrato = montar_extrato(D("1000"), itens)
    assert [i["id"] for i in extrato["itens"]] == [1, 3, 9]  # data, depois baixa antes de movimento
    assert [i["saldo_apos"] for i in extrato["itens"]] == [D("1500"), D("1200"), D("1150")]
    assert extrato["totais"] == {"entradas": D("500"), "saidas": D("350"), "saldo_final": D("1150")}
    assert montar_extrato(D("10"), [])["totais"]["saldo_final"] == D("10")


def test_validacoes_de_conta_e_ajuste() -> None:
    assert ContaCreate(nome="  Itaú  ").nome == "Itaú"
    with pytest.raises(ValidationError):
        ContaCreate(nome=" a ")
    with pytest.raises(ValidationError):
        ContaCreate(nome="Banco", tipo="cripto")  # type: ignore[arg-type]
    with pytest.raises(ValidationError):
        AjusteCreate(valor=D("0"), data=date(2026, 10, 1), motivo="correção do saldo")
    with pytest.raises(ValidationError):
        AjusteCreate(valor=D("5"), data=date(2026, 10, 1), motivo="curt")
    assert AjusteCreate(valor=D("-5"), data=date(2026, 10, 1), motivo="conferido no banco").valor == D("-5")


def _chamar(metodo: str, url: str, *resultados: FakeResult, perfil: str = "administrador", permissoes=None, json=None):
    usuario = usuario_teste(perfil, {"finance.view"} if permissoes is None else permissoes)
    object.__setattr__(usuario, "csrf_hash", hash_token("csrf-teste"))
    app.dependency_overrides[get_session] = sessao_override(*resultados)
    app.dependency_overrides[obter_usuario_atual] = auth_override(usuario)
    try:
        return TestClient(app).request(metodo, url, json=json, headers={"X-CSRF-Token": "csrf-teste"})
    finally:
        app.dependency_overrides.clear()


def test_contas_exigem_permissao_e_validam_o_corpo() -> None:
    base = "/v1/admin/financeiro/contas"
    assert _chamar("GET", base, perfil="operador", permissoes=set()).status_code == 403
    assert (
        _chamar("POST", base, perfil="operador", permissoes={"finance.view"}, json={"nome": "Caixa"}).status_code == 403
    )
    assert _chamar("POST", base, json={"nome": "x"}).status_code == 422
    transferencia = {"origem_id": 1, "destino_id": 1, "valor": "10", "data": "2026-10-01"}
    assert _chamar("POST", f"{base}/transferencias", json=transferencia).status_code == 422
    assert (
        _chamar(
            "POST",
            f"{base}/1/ajustes",
            perfil="operador",
            permissoes={"finance.manage"},
            json={"valor": "5", "data": "2026-10-01", "motivo": "conferido no banco"},
        ).status_code
        == 403
    )


def test_fluxo_usa_o_saldo_das_contas_quando_nao_informado(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(fluxo, "hoje_brasil", lambda: date(2026, 12, 30))
    conta = _conta(1, "1500", date(2026, 12, 1))
    # 1) parcelas em aberto, 2) contas ativas, 3) baixas por conta, 4) movimentos por conta
    resposta = _chamar(
        "GET",
        "/v1/admin/financeiro/fluxo-caixa?dias=30&agrupamento=mes",
        FakeResult(itens=[("pagar", date(2027, 1, 5), D("500"))]),
        FakeResult(itens=[conta]),
        FakeResult(itens=[(1, D("250"))]),
        FakeResult(itens=[]),
    )
    corpo = resposta.json()
    assert resposta.status_code == 200
    assert corpo["saldo_origem"] == "contas" and corpo["contas_consideradas"] == 1
    assert corpo["saldo_inicial"] == "1750"  # 1500 + 250 de baixas
    assert corpo["cenarios"]["base"]["totais"]["saldo_final"] == "1250"


def test_fluxo_com_saldo_informado_ignora_as_contas(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(fluxo, "hoje_brasil", lambda: date(2026, 12, 30))
    resposta = _chamar("GET", "/v1/admin/financeiro/fluxo-caixa?saldo_inicial=100", FakeResult(itens=[]))
    corpo = resposta.json()
    assert (corpo["saldo_origem"], corpo["contas_consideradas"], corpo["saldo_inicial"]) == ("informado", 0, "100")


def test_fluxo_sem_contas_e_sem_saldo_parte_de_zero(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(fluxo, "hoje_brasil", lambda: date(2026, 12, 30))
    resposta = _chamar("GET", "/v1/admin/financeiro/fluxo-caixa", FakeResult(itens=[]), FakeResult(itens=[]))
    corpo = resposta.json()
    assert (corpo["saldo_origem"], corpo["contas_consideradas"], corpo["saldo_inicial"]) == ("informado", 0, "0")


def test_extrato_de_periodo_anterior_a_abertura_comeca_em_zero(monkeypatch: pytest.MonkeyPatch) -> None:
    import app.api.financeiro.contas as modulo

    monkeypatch.setattr(modulo, "hoje_brasil", lambda: date(2026, 12, 30))
    conta = _conta(1, "1000", date(2026, 12, 15))
    resposta = _chamar(
        "GET",
        "/v1/admin/financeiro/contas/1/extrato?inicio=2026-12-01&fim=2026-12-10",
        FakeResult(scalar=conta),
        FakeResult(itens=[]),
        FakeResult(itens=[]),
    )
    corpo = resposta.json()
    assert resposta.status_code == 200
    assert (corpo["saldo_anterior"], corpo["totais"]["saldo_final"]) == ("0", "0")


def test_realizado_incorpora_variacoes_que_nao_sao_baixas() -> None:
    from app.api.financeiro.fluxo_caixa import realizar

    baixas = [("receber", date(2026, 12, 20), D("100"))]
    variacoes = [(date(2026, 12, 15), D("1000")), (date(2026, 12, 22), D("-50"))]
    r = realizar(baixas, date(2026, 12, 1), date(2026, 12, 30), "mes", D("0"), variacoes)
    assert r["totais"]["saldo_final"] == D("1050")
    assert (r["totais"]["entradas"], r["totais"]["outras_variacoes"]) == (D("100"), D("950"))
    # sem variações, o comportamento anterior se mantém
    assert realizar(baixas, date(2026, 12, 1), date(2026, 12, 30), "mes", D("5"))["totais"]["saldo_final"] == D("105")
