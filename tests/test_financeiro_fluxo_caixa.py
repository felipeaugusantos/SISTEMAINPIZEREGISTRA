from datetime import date
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

import app.api.financeiro.fluxo_caixa as modulo
from app.api.financeiro.fluxo_caixa import ajustar, periodos, projetar, realizar
from app.auth import obter_usuario_atual
from app.database import get_session
from app.main import app
from tests.conftest import FakeResult, auth_override, sessao_override, usuario_teste

HOJE = date(2026, 12, 30)
D = Decimal


def _cenario(resultado: dict, nome: str) -> dict:
    return resultado["cenarios"][nome]


def test_periodos_por_dia_semana_e_mes_cobrem_a_janela_sem_lacunas() -> None:
    fim = date(2027, 1, 29)
    assert len(periodos(HOJE, date(2027, 1, 3), "dia")) == 5
    semanas = periodos(HOJE, fim, "semana")
    assert semanas[0] == (date(2026, 12, 30), date(2027, 1, 5))
    assert semanas[-1][1] == fim
    meses = periodos(HOJE, fim, "mes")
    assert meses == [(date(2026, 12, 30), date(2026, 12, 31)), (date(2027, 1, 1), fim)]
    for lista in (semanas, meses):
        for (_, termino), (proximo_inicio, _) in zip(lista, lista[1:], strict=False):
            assert (proximo_inicio - termino).days == 1


def test_projecao_base_soma_pendencias_e_parte_do_saldo_informado() -> None:
    pendencias = [
        ("receber", date(2027, 1, 5), D("500")),
        ("pagar", date(2027, 1, 3), D("800")),
        ("pagar", date(2027, 3, 1), D("999")),  # fora da janela
    ]
    resultado = projetar(pendencias, HOJE, 30, "semana", D("1000"))
    base = _cenario(resultado, "base")
    assert base["totais"]["entradas"] == D("500")
    assert base["totais"]["saidas"] == D("800")
    assert base["totais"]["saldo_final"] == D("700")
    assert base["periodos"][0]["saldo_final"] == D("700")
    assert base["menor_saldo"] == {"valor": D("200"), "inicio": date(2027, 1, 3), "fim": date(2027, 1, 3)}
    assert base["primeiro_saldo_negativo"] is None


def test_parcela_vencida_entra_hoje_e_e_contada_a_parte() -> None:
    pendencias = [("receber", date(2026, 12, 1), D("300")), ("pagar", date(2026, 12, 10), D("100"))]
    resultado = projetar(pendencias, HOJE, 30, "dia", D("0"))
    primeiro_dia = _cenario(resultado, "base")["periodos"][0]
    assert primeiro_dia["inicio"] == HOJE
    assert primeiro_dia["entradas"] == D("300")
    assert primeiro_dia["saidas"] == D("100")
    assert resultado["vencidas"]["receber"] == {"quantidade": 1, "valor": D("300")}
    assert resultado["vencidas"]["pagar"] == {"quantidade": 1, "valor": D("100")}


def test_cenario_conservador_atrasa_e_reduz_so_os_recebimentos() -> None:
    pendencias = [("receber", date(2027, 1, 5), D("1000")), ("pagar", date(2027, 1, 5), D("400"))]
    resultado = projetar(pendencias, HOJE, 60, "mes", D("0"), atraso_dias=15, reducao_pct=D("10"))
    totais = _cenario(resultado, "conservador")["totais"]
    assert totais["entradas"] == D("900.00")
    assert totais["saidas"] == D("400")
    data, valor = ajustar("receber", date(2027, 1, 5), D("1000"), HOJE, "conservador", 15, D("10"), 7, D("5"))
    assert (data, valor) == (date(2027, 1, 20), D("900.00"))
    pagar = ajustar("pagar", date(2027, 1, 5), D("400"), HOJE, "conservador", 15, D("10"), 7, D("5"))
    assert pagar == (date(2027, 1, 5), D("400"))


def test_cenario_otimista_antecipa_mas_nunca_antes_de_hoje() -> None:
    data, valor = ajustar("receber", date(2027, 1, 20), D("1000"), HOJE, "otimista", 15, D("10"), 7, D("5"))
    assert (data, valor) == (date(2027, 1, 13), D("1050.00"))
    # Vence em 3 dias: antecipar 7 recairia antes de hoje, então fica em hoje.
    data, _ = ajustar("receber", date(2027, 1, 2), D("1000"), HOJE, "otimista", 15, D("10"), 7, D("5"))
    assert data == HOJE
    data, _ = ajustar("receber", date(2026, 11, 1), D("1000"), HOJE, "otimista", 15, D("10"), 7, D("5"))
    assert data == HOJE


def test_conservador_pode_empurrar_recebimento_para_fora_da_janela() -> None:
    pendencias = [("receber", date(2027, 1, 25), D("1000"))]
    resultado = projetar(pendencias, HOJE, 30, "semana", D("0"), atraso_dias=15)
    assert _cenario(resultado, "base")["totais"]["entradas"] == D("1000")
    assert _cenario(resultado, "conservador")["totais"]["entradas"] == D("0")


def test_saldo_negativo_e_sinalizado_no_primeiro_periodo_em_que_ocorre() -> None:
    pendencias = [("pagar", date(2027, 1, 10), D("500")), ("receber", date(2027, 1, 25), D("2000"))]
    resultado = projetar(pendencias, HOJE, 30, "semana", D("100"))
    base = _cenario(resultado, "base")
    assert base["primeiro_saldo_negativo"]["valor"] == D("-400")
    assert base["primeiro_saldo_negativo"]["inicio"] == date(2027, 1, 10)
    assert base["menor_saldo"]["valor"] == D("-400")
    assert base["totais"]["saldo_final"] == D("1600")
    negativos = [p["negativo"] for p in base["periodos"]]
    assert negativos[:1] == [False] and True in negativos


@pytest.mark.parametrize("agrupamento", ["dia", "semana", "mes"])
def test_falta_de_caixa_dentro_do_periodo_nao_some_com_o_agrupamento(agrupamento: str) -> None:
    # Saldo 100, paga 500 hoje e só recebe 1000 dois dias depois: faltam 400 por dois dias,
    # mesmo que o saldo ao fim da semana ou do mês seja positivo.
    pendencias = [("pagar", HOJE, D("500")), ("receber", date(2027, 1, 1), D("1000"))]
    base = _cenario(projetar(pendencias, HOJE, 30, agrupamento, D("100")), "base")
    assert base["menor_saldo"] == {"valor": D("-400"), "inicio": HOJE, "fim": HOJE}
    assert base["primeiro_saldo_negativo"]["valor"] == D("-400")
    assert base["periodos"][0]["negativo"] is True
    assert base["periodos"][0]["saldo_minimo"] == D("-400")
    assert base["totais"]["saldo_final"] == D("600")


def test_sem_pendencias_devolve_saldo_constante() -> None:
    resultado = projetar([], HOJE, 30, "mes", D("250"))
    for nome in ("base", "conservador", "otimista"):
        cenario = _cenario(resultado, nome)
        assert cenario["totais"]["liquido"] == D("0")
        assert all(p["saldo_final"] == D("250") for p in cenario["periodos"])
    assert resultado["total_parcelas"] == 0


def _chamar(url: str, *linhas: tuple, perfil: str = "operador", permissoes: set[str] | None = None):
    app.dependency_overrides[get_session] = sessao_override(FakeResult(itens=list(linhas)))
    app.dependency_overrides[obter_usuario_atual] = auth_override(
        usuario_teste(perfil, {"finance.view"} if permissoes is None else permissoes)
    )
    try:
        return TestClient(app).get(url)
    finally:
        app.dependency_overrides.clear()


def test_endpoint_devolve_tres_cenarios_e_ignora_pendente_zerado(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(modulo, "hoje_brasil", lambda: HOJE)
    resposta = _chamar(
        "/v1/admin/financeiro/fluxo-caixa?dias=30&agrupamento=semana&saldo_inicial=1000.50",
        ("receber", date(2027, 1, 5), D("500.00")),
        ("pagar", date(2027, 1, 3), D("800.00")),
        ("pagar", date(2027, 1, 4), D("0")),
    )
    assert resposta.status_code == 200
    corpo = resposta.json()
    assert set(corpo["cenarios"]) == {"base", "conservador", "otimista"}
    assert corpo["total_parcelas"] == 2
    assert corpo["saldo_inicial"] == "1000.50"
    assert corpo["referencia"] == "2026-12-30"
    base = corpo["cenarios"]["base"]
    assert base["totais"]["saldo_final"] == "700.50"
    assert base["periodos"][0]["inicio"] == "2026-12-30"


def test_endpoint_valida_parametros_e_exige_permissao(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(modulo, "hoje_brasil", lambda: HOJE)
    assert _chamar("/v1/admin/financeiro/fluxo-caixa?dias=3").status_code == 422
    assert _chamar("/v1/admin/financeiro/fluxo-caixa?agrupamento=ano").status_code == 422
    assert _chamar("/v1/admin/financeiro/fluxo-caixa?reducao_pct=150").status_code == 422
    assert _chamar("/v1/admin/financeiro/fluxo-caixa", permissoes=set()).status_code == 403


def test_realizado_soma_baixas_por_periodo_e_acumula_o_saldo() -> None:
    baixas = [
        ("receber", date(2026, 12, 2), D("1000")),
        ("receber", date(2026, 12, 9), D("500")),
        ("pagar", date(2026, 12, 3), D("300")),
        ("pagar", date(2026, 12, 20), D("2000")),
        ("receber", date(2026, 11, 30), D("999")),  # antes do período
    ]
    r = realizar(baixas, date(2026, 12, 1), date(2026, 12, 30), "semana", D("100"))
    assert r["totais"] == {
        "entradas": D("1500"),
        "saidas": D("2300"),
        "liquido": D("-800"),
        "outras_variacoes": D("0"),
        "saldo_final": D("-700"),
    }
    assert r["quantidade"] == {"receber": 2, "pagar": 2}
    assert [p["saldo_final"] for p in r["periodos"]][:2] == [D("800"), D("1300")]
    assert r["periodos"][-1]["negativo"] is True
    assert r["periodos"][0]["inicio"] == date(2026, 12, 1)


def test_realizado_por_mes_cobre_o_periodo_e_sem_baixas_mantem_o_saldo() -> None:
    r = realizar([], date(2026, 11, 15), date(2027, 1, 10), "mes", D("50"))
    assert [(p["inicio"], p["fim"]) for p in r["periodos"]][0] == (date(2026, 11, 15), date(2026, 11, 30))
    assert r["periodos"][-1]["fim"] == date(2027, 1, 10)
    assert all(p["saldo_final"] == D("50") for p in r["periodos"])


def test_endpoint_realizado_devolve_totais_e_valida_periodo(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(modulo, "hoje_brasil", lambda: HOJE)
    resposta = _chamar(
        "/v1/admin/financeiro/fluxo-caixa/realizado?inicio=2026-12-01&fim=2026-12-30&agrupamento=mes&saldo_inicial=10",
        ("receber", date(2026, 12, 5), D("200.00")),
        ("pagar", date(2026, 12, 6), D("50.50")),
    )
    assert resposta.status_code == 200
    corpo = resposta.json()
    assert corpo["totais"]["saldo_final"] == "159.50"
    assert corpo["quantidade"] == {"receber": 1, "pagar": 1}
    assert corpo["periodos"][0]["inicio"] == "2026-12-01"
    padrao = _chamar("/v1/admin/financeiro/fluxo-caixa/realizado")
    assert padrao.status_code == 200
    assert padrao.json()["inicio"] == "2026-12-01" and padrao.json()["fim"] == "2026-12-30"
    base = "/v1/admin/financeiro/fluxo-caixa/realizado"
    assert _chamar(f"{base}?inicio=2026-12-10&fim=2026-12-01").status_code == 422
    assert _chamar(f"{base}?inicio=2025-01-01&fim=2026-12-30").status_code == 422
    assert _chamar(base, permissoes=set()).status_code == 403


def test_comparar_previsto_e_realizado_por_periodo() -> None:
    from app.api.financeiro.fluxo_caixa import comparar

    previstos = [
        ("receber", date(2026, 12, 5), D("1000")),
        ("receber", date(2026, 12, 20), D("500")),
        ("pagar", date(2026, 12, 10), D("400")),
        ("pagar", date(2027, 1, 3), D("999")),  # fora do período
    ]
    baixas = [
        ("receber", date(2026, 12, 6), D("1000")),
        ("receber", date(2026, 12, 28), D("250")),  # parcela de 20/12 paga com atraso, em outra semana
        ("pagar", date(2026, 12, 10), D("450")),
    ]
    r = comparar(previstos, baixas, date(2026, 12, 1), date(2026, 12, 31), "mes")
    [mes] = r["periodos"]
    assert (mes["previsto_entradas"], mes["realizado_entradas"]) == (D("1500"), D("1250"))
    assert (mes["previsto_saidas"], mes["realizado_saidas"]) == (D("400"), D("450"))
    assert (mes["resultado_previsto"], mes["resultado_realizado"], mes["diferenca"]) == (D("1100"), D("800"), D("-300"))
    assert (mes["execucao_entradas_pct"], mes["execucao_saidas_pct"]) == (D("83.3"), D("112.5"))
    assert r["totais"]["diferenca"] == D("-300")


def test_comparar_sem_previsto_nao_calcula_percentual_e_respeita_agrupamento() -> None:
    from app.api.financeiro.fluxo_caixa import comparar

    r = comparar([], [("receber", date(2026, 12, 9), D("70"))], date(2026, 12, 1), date(2026, 12, 14), "semana")
    assert [(p["inicio"], p["fim"]) for p in r["periodos"]] == [
        (date(2026, 12, 1), date(2026, 12, 7)),
        (date(2026, 12, 8), date(2026, 12, 14)),
    ]
    assert r["periodos"][1]["execucao_entradas_pct"] is None
    assert r["periodos"][1]["diferenca"] == D("70")


def _chamar_seq(url: str, *resultados: FakeResult, permissoes: set[str] | None = None):
    app.dependency_overrides[get_session] = sessao_override(*resultados)
    app.dependency_overrides[obter_usuario_atual] = auth_override(
        usuario_teste("operador", {"finance.view"} if permissoes is None else permissoes)
    )
    try:
        return TestClient(app).get(url)
    finally:
        app.dependency_overrides.clear()


def test_previsto_realizado_valida_periodo_e_exige_permissao(monkeypatch) -> None:
    monkeypatch.setattr(modulo, "hoje_brasil", lambda: date(2026, 12, 30))
    url = "/v1/admin/financeiro/fluxo-caixa/previsto-realizado"
    assert _chamar_seq(f"{url}?inicio=2026-12-10&fim=2026-12-01").status_code == 422
    assert _chamar_seq(f"{url}?inicio=2025-01-01&fim=2026-12-30").status_code == 422
    assert _chamar_seq(url, permissoes=set()).status_code == 403
    resposta = _chamar_seq(
        f"{url}?inicio=2026-12-01&fim=2026-12-30&agrupamento=mes",
        FakeResult(itens=[("receber", date(2026, 12, 5), D("1000"))]),
        FakeResult(itens=[("receber", date(2026, 12, 6), D("1000"))]),
        FakeResult(itens=[("pagar", 2, D("300"))]),
    )
    corpo = resposta.json()
    assert resposta.status_code == 200
    assert corpo["totais"]["diferenca"] == "0"
    assert corpo["vencido_em_aberto"]["pagar"] == {"quantidade": 2, "valor": "300"}
    assert corpo["vencido_em_aberto"]["receber"]["quantidade"] == 0
