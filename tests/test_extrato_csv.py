from datetime import date
from decimal import Decimal

import pytest

from app.extrato_csv import CsvInvalidoError, parsear_csv, parsear_data, parsear_valor

D = Decimal


@pytest.mark.parametrize(
    ("bruto", "esperado"),
    [
        ("1.234,56", D("1234.56")),
        ("-1.234,56", D("-1234.56")),
        ("1234.56", D("1234.56")),
        ("-1234.56", D("-1234.56")),
        ("R$ 50,00", D("50.00")),
        ("(50,00)", D("-50.00")),
        ("50,00-", D("-50.00")),
        ("50,00 D", D("-50.00")),
        ("50,00 C", D("50.00")),
        ("1.234", D("1234")),
        ("12.345.678", D("12345678")),
        ("12.34", D("12.34")),
        ("1,234.56", D("1234.56")),
        ("0,5", D("0.5")),
    ],
)
def test_valores_em_formatos_brasileiros_e_internacionais(bruto: str, esperado: Decimal) -> None:
    assert parsear_valor(bruto) == esperado


@pytest.mark.parametrize("bruto", ["", "abc", "12,345", "1,2,3x", "--5"])
def test_valores_invalidos(bruto: str) -> None:
    with pytest.raises(ValueError):
        parsear_valor(bruto)


def test_datas() -> None:
    assert parsear_data("05/10/2026") == date(2026, 10, 5)
    assert parsear_data("5/10/26") == date(2026, 10, 5)
    assert parsear_data("2026-10-05") == date(2026, 10, 5)
    assert parsear_data("05-10-2026") == date(2026, 10, 5)
    assert parsear_data("05.10.2026 14:30") == date(2026, 10, 5)
    with pytest.raises(ValueError):
        parsear_data("31/02/2026")
    with pytest.raises(ValueError):
        parsear_data("Saldo final")


def test_csv_com_valor_assinado_e_titulo_antes_do_cabecalho() -> None:
    texto = (
        "Extrato conta corrente\nAgência 0001;Conta 12345-6\n\n"
        "Data;Histórico;Documento;Valor\n"
        "05/10/2026;PIX RECEBIDO ACME;123;1.500,00\n"
        "06/10/2026;TARIFA BANCARIA;;-39,90\n"
        "\n"
        "Saldo final;;;5.000,00\n"
    )
    r = parsear_csv(texto)
    assert [(t.data, t.valor, t.tipo, t.descricao) for t in r.transacoes] == [
        (date(2026, 10, 5), D("1500.00"), "credito", "PIX RECEBIDO ACME"),
        (date(2026, 10, 6), D("-39.90"), "debito", "TARIFA BANCARIA"),
    ]
    assert r.total_linhas == 3
    assert [(linha, "data" in motivo) for linha, motivo in r.erros] == [(8, True)]


def test_csv_com_colunas_de_credito_e_debito_separadas_em_latin1() -> None:
    texto = 'Data,Descrição,Crédito,Débito\n01/10/2026,Honorários,"1.000,00",\n02/10/2026,Energia,,"300,00"\n'
    r = parsear_csv(texto.encode("latin-1"))
    assert [(t.valor, t.tipo) for t in r.transacoes] == [(D("1000.00"), "credito"), (D("-300.00"), "debito")]
    assert r.erros == []


def test_csv_com_coluna_de_tipo_define_o_sentido() -> None:
    texto = "Data;Descrição;Valor;Tipo\n01/10/2026;Pagamento fornecedor;300,00;D\n02/10/2026;Recebimento;100,00;C\n"
    r = parsear_csv(texto)
    assert [t.valor for t in r.transacoes] == [D("-300.00"), D("100.00")]


def test_identificador_e_estavel_e_distingue_linhas_identicas() -> None:
    texto = "Data;Descrição;Valor\n01/10/2026;Café;-10,00\n01/10/2026;Café;-10,00\n02/10/2026;Café;-10,00\n"
    a = parsear_csv(texto)
    ids = [t.fitid for t in a.transacoes]
    assert len(set(ids)) == 3  # duas linhas idênticas no mesmo dia continuam sendo duas transações
    assert [t.fitid for t in parsear_csv(texto).transacoes] == ids  # reimportar gera os mesmos ids
    # Extrato que se sobrepõe: a primeira linha do dia mantém o identificador.
    sobreposto = parsear_csv("Data;Descrição;Valor\n01/10/2026;Café;-10,00\n")
    assert sobreposto.transacoes[0].fitid == ids[0]


def test_csv_sem_cabecalho_reconhecivel_ou_sem_transacao_valida() -> None:
    with pytest.raises(CsvInvalidoError, match="cabeçalho"):
        parsear_csv("a;b;c\n1;2;3\n")
    with pytest.raises(CsvInvalidoError, match="vazio"):
        parsear_csv("  \n\n")
    with pytest.raises(CsvInvalidoError, match="linha 2"):
        parsear_csv("Data;Descrição;Valor\nontem;algo;10,00\n")


def _enviar(url: str, nome: str, conteudo: bytes, *resultados, perfil="administrador", permissoes=None):
    from fastapi.testclient import TestClient

    from app.auth import hash_token, obter_usuario_atual
    from app.database import get_session
    from app.main import app
    from tests.conftest import auth_override, sessao_override, usuario_teste

    usuario = usuario_teste(perfil, {"finance.manage"} if permissoes is None else permissoes)
    object.__setattr__(usuario, "csrf_hash", hash_token("csrf-teste"))
    app.dependency_overrides[get_session] = sessao_override(*resultados)
    app.dependency_overrides[obter_usuario_atual] = auth_override(usuario)
    try:
        return TestClient(app).post(url, files={"arquivo": (nome, conteudo)}, headers={"X-CSRF-Token": "csrf-teste"})
    finally:
        app.dependency_overrides.clear()


def test_previa_endpoint_valida_permissao_e_arquivo() -> None:
    from tests.conftest import FakeResult

    url = "/v1/admin/financeiro/conciliacao/importar/previa"
    csv_ok = b"Data;Historico;Valor\n05/10/2026;PIX;100,00\n"
    assert _enviar(url, "x.csv", csv_ok, perfil="operador", permissoes={"finance.view"}).status_code == 403
    invalido = _enviar(url, "x.csv", b"a;b\n1;2\n")
    assert invalido.status_code == 422 and "cabeçalho" in invalido.json()["detail"]
    ofx_quebrado = _enviar(url, "x.ofx", b"nada de ofx")
    assert ofx_quebrado.status_code == 422
    # 1) extrato com o mesmo hash (nenhum), 2) fitids já existentes (nenhum)
    ok = _enviar(url, "x.csv", csv_ok, FakeResult(scalar=None), FakeResult(itens=[]))
    corpo = ok.json()
    assert ok.status_code == 200
    assert (corpo["formato"], corpo["total"], corpo["novas"], corpo["ja_importado"]) == ("csv", 1, 1, None)
    assert corpo["amostra"][0]["descricao"] == "PIX" and corpo["inicio"] == "2026-10-05"


def test_mesmo_valor_com_precisoes_diferentes_gera_o_mesmo_identificador() -> None:
    ids = {
        parsear_csv(f"Data;Descrição;Valor\n01/10/2026;Café;{valor}\n").transacoes[0].fitid
        for valor in ("100", "100,0", "100,00", "100.00")
    }
    assert len(ids) == 1
    r = parsear_csv("Data;Descrição;Valor\n01/10/2026;Café;100\n01/10/2026;Café;100,00\n")
    assert len({t.fitid for t in r.transacoes}) == 2  # a segunda é outra ocorrência, não a mesma linha


def test_separador_e_validado_pelo_cabecalho_mesmo_com_virgulas_nos_dados() -> None:
    texto = (
        "Data;Descrição;Valor\n"
        "01/10/2026;Pagamento loja, filial, centro, SP;10,00\n"
        "02/10/2026;Pagamento loja, filial, centro, SP;20,00\n"
    )
    r = parsear_csv(texto)
    assert [t.valor for t in r.transacoes] == [D("10.00"), D("20.00")]
    assert r.transacoes[0].descricao == "Pagamento loja, filial, centro, SP"
    # CSV separado por vírgula continua funcionando
    assert parsear_csv('Data,Descrição,Valor\n01/10/2026,Café,"-10,00"\n').transacoes[0].valor == D("-10.00")
