import asyncio
from datetime import date
from decimal import Decimal

from fastapi import HTTPException
from sqlalchemy.dialects import postgresql
from sqlalchemy.schema import CreateIndex
from starlette.requests import Request

from app.api.conciliacao import (
    TAMANHO_MAXIMO_OFX,
    ConciliarManualInput,
    MotivoInput,
    _tentar_conciliar_automaticamente,
    conciliar_manualmente,
    desconciliar_transacao,
    ignorar_transacao,
    importar_extrato,
    listar_transacoes,
    pontuar,
    reabrir_transacao,
    resumir,
    sugerir_parcelas,
    tipo_lancamento_esperado,
)
from app.models import ParcelaFinanceira, TransacaoBancaria
from tests.conftest import FakeResult, FakeSession, usuario_teste

# --- Achado FASE7-3 da auditoria (04/09/2026): conciliação bancária. ---


def test_indice_bloqueia_duas_transacoes_conciliadas_na_mesma_parcela() -> None:
    indice = next(
        indice
        for indice in TransacaoBancaria.__table__.indexes
        if indice.name == "uq_transacoes_bancarias_parcela_conciliada"
    )

    assert indice.unique is True
    assert str(indice.dialect_options["postgresql"]["where"]) == "status = 'conciliada' AND parcela_id IS NOT NULL"
    sql = str(CreateIndex(indice).compile(dialect=postgresql.dialect()))
    assert "UNIQUE INDEX" in sql
    assert "WHERE status = 'conciliada' AND parcela_id IS NOT NULL" in sql


def _request() -> Request:
    return Request(
        {
            "type": "http",
            "method": "POST",
            "path": "/v1/admin/financeiro/conciliacao/1/conciliar",
            "headers": [],
            "client": ("127.0.0.1", 12345),
            "scheme": "http",
        }
    )


def _transacao(**kwargs: object) -> TransacaoBancaria:
    base: dict = {
        "id": 1,
        "organizacao_id": 1,
        "extrato_id": 1,
        "fitid": "abc123",
        "data": date(2026, 1, 15),
        "valor": Decimal("500.00"),
        "tipo": "credito",
        "descricao": "pagamento",
        "status": "pendente",
    }
    base.update(kwargs)
    return TransacaoBancaria(**base)


async def test_tentar_conciliar_automaticamente_com_uma_correspondencia() -> None:
    transacao = _transacao()
    session = FakeSession([FakeResult(itens=[42]), FakeResult(itens=[])])

    await _tentar_conciliar_automaticamente(session, 1, transacao)

    assert transacao.status == "conciliada"
    assert transacao.parcela_id == 42
    assert transacao.conciliado_por == "sistema (automático)"


async def test_tentar_conciliar_automaticamente_sem_correspondencia_fica_pendente() -> None:
    transacao = _transacao()
    session = FakeSession([FakeResult(itens=[])])

    await _tentar_conciliar_automaticamente(session, 1, transacao)

    assert transacao.status == "pendente"
    assert transacao.parcela_id is None


async def test_tentar_conciliar_automaticamente_com_multiplas_correspondencias_fica_pendente() -> None:
    transacao = _transacao()
    session = FakeSession([FakeResult(itens=[42, 43]), FakeResult(itens=[])])

    await _tentar_conciliar_automaticamente(session, 1, transacao)

    assert transacao.status == "pendente"


async def test_tentar_conciliar_automaticamente_exclui_parcelas_ja_vinculadas() -> None:
    transacao = _transacao()
    # duas candidatas por valor+data, mas uma já está vinculada a outra transação
    session = FakeSession([FakeResult(itens=[42, 43]), FakeResult(itens=[42])])

    await _tentar_conciliar_automaticamente(session, 1, transacao)

    assert transacao.status == "conciliada"
    assert transacao.parcela_id == 43


async def test_tentar_conciliar_automaticamente_concilia_debito_com_conta_a_pagar() -> None:
    transacao = _transacao(tipo="debito")
    session = FakeSession([FakeResult(itens=[77]), FakeResult(itens=[])])

    await _tentar_conciliar_automaticamente(session, 1, transacao)

    assert transacao.status == "conciliada"
    assert transacao.parcela_id == 77
    # o filtro pelo tipo do lançamento vai na própria consulta: débito só casa com "pagar"
    assert "lancamentos_financeiros.tipo" in str(session.executados[0])
    assert session.executados[0].compile().params.get("tipo_1") == "pagar"


def test_tipo_lancamento_esperado_credito_recebe_e_debito_paga() -> None:
    assert tipo_lancamento_esperado("credito") == "receber"
    assert tipo_lancamento_esperado("debito") == "pagar"


async def test_conciliar_manualmente_com_sucesso() -> None:
    transacao = _transacao()
    parcela = ParcelaFinanceira(
        id=42, organizacao_id=1, lancamento_id=1, numero=1, valor_pago=Decimal("500.00"), status="paga"
    )
    session = FakeSession(
        [
            FakeResult(scalar=transacao),
            FakeResult(scalar=parcela),
            FakeResult(scalar="receber"),
            FakeResult(scalar=None),
        ]
    )

    resultado = await conciliar_manualmente(
        1, ConciliarManualInput(parcela_id=42), _request(), session, usuario_teste("administrador", {"finance.manage"})
    )

    assert resultado == {"status": "conciliada"}
    assert transacao.status == "conciliada"
    assert transacao.parcela_id == 42


async def test_conciliar_manualmente_ja_conciliada_retorna_409() -> None:
    transacao = _transacao(status="conciliada")
    session = FakeSession([FakeResult(scalar=transacao)])
    try:
        await conciliar_manualmente(
            1,
            ConciliarManualInput(parcela_id=42),
            _request(),
            session,
            usuario_teste("administrador", {"finance.manage"}),
        )
        raise AssertionError("deveria ter levantado HTTPException")
    except HTTPException as exc:
        assert exc.status_code == 409


async def test_conciliar_manualmente_valor_divergente_retorna_422() -> None:
    transacao = _transacao(valor=Decimal("500.00"))
    parcela = ParcelaFinanceira(
        id=42, organizacao_id=1, lancamento_id=1, numero=1, valor_pago=Decimal("999.00"), status="paga"
    )
    session = FakeSession([FakeResult(scalar=transacao), FakeResult(scalar=parcela)])
    try:
        await conciliar_manualmente(
            1,
            ConciliarManualInput(parcela_id=42),
            _request(),
            session,
            usuario_teste("administrador", {"finance.manage"}),
        )
        raise AssertionError("deveria ter levantado HTTPException")
    except HTTPException as exc:
        assert exc.status_code == 422


def test_conciliar_manualmente_rejeita_tipo_de_lancamento_incompativel() -> None:
    # débito do extrato com parcela de conta a receber: o dinheiro saiu, a parcela é de entrada
    transacao = _transacao(tipo="debito")
    parcela = ParcelaFinanceira(
        id=42, organizacao_id=1, lancamento_id=1, numero=1, valor_pago=Decimal("500.00"), status="paga"
    )
    session = FakeSession([FakeResult(scalar=transacao), FakeResult(scalar=parcela), FakeResult(scalar="receber")])
    try:
        asyncio.run(
            conciliar_manualmente(
                1,
                ConciliarManualInput(parcela_id=42),
                _request(),
                session,
                usuario_teste("administrador", {"finance.manage"}),
            )
        )
        raise AssertionError("deveria ter levantado HTTPException")
    except HTTPException as exc:
        assert exc.status_code == 422
        assert "conta a pagar" in exc.detail


async def test_conciliar_manualmente_debito_com_conta_a_pagar() -> None:
    transacao = _transacao(tipo="debito")
    parcela = ParcelaFinanceira(
        id=42, organizacao_id=1, lancamento_id=1, numero=1, valor_pago=Decimal("500.00"), status="paga"
    )
    session = FakeSession(
        [FakeResult(scalar=transacao), FakeResult(scalar=parcela), FakeResult(scalar="pagar"), FakeResult(scalar=None)]
    )
    resultado = await conciliar_manualmente(
        1, ConciliarManualInput(parcela_id=42), _request(), session, usuario_teste("administrador", {"finance.manage"})
    )
    assert resultado == {"status": "conciliada"}
    assert transacao.parcela_id == 42


def test_conciliar_manualmente_rejeita_parcela_nao_paga() -> None:
    transacao = _transacao()
    parcela = ParcelaFinanceira(
        id=42, organizacao_id=1, lancamento_id=1, numero=1, valor_pago=Decimal("500.00"), status="aberta"
    )
    session = FakeSession([FakeResult(scalar=transacao), FakeResult(scalar=parcela)])
    try:
        asyncio.run(
            conciliar_manualmente(
                1,
                ConciliarManualInput(parcela_id=42),
                _request(),
                session,
                usuario_teste("administrador", {"finance.manage"}),
            )
        )
        raise AssertionError("deveria ter levantado HTTPException")
    except HTTPException as exc:
        assert exc.status_code == 422


def test_conciliar_manualmente_rejeita_parcela_ja_vinculada() -> None:
    transacao = _transacao()
    parcela = ParcelaFinanceira(
        id=42, organizacao_id=1, lancamento_id=1, numero=1, valor_pago=Decimal("500.00"), status="paga"
    )
    session = FakeSession(
        [FakeResult(scalar=transacao), FakeResult(scalar=parcela), FakeResult(scalar="receber"), FakeResult(scalar=99)]
    )
    try:
        asyncio.run(
            conciliar_manualmente(
                1,
                ConciliarManualInput(parcela_id=42),
                _request(),
                session,
                usuario_teste("administrador", {"finance.manage"}),
            )
        )
        raise AssertionError("deveria ter levantado HTTPException")
    except HTTPException as exc:
        assert exc.status_code == 409


async def test_ignorar_transacao_com_sucesso() -> None:
    transacao = _transacao()
    session = FakeSession([FakeResult(scalar=transacao)])

    resultado = await ignorar_transacao(1, _request(), session, usuario_teste("administrador", {"finance.manage"}))

    assert resultado == {"status": "ignorada"}
    assert transacao.status == "ignorada"


async def test_ignorar_transacao_ja_conciliada_retorna_409() -> None:
    transacao = _transacao(status="conciliada")
    session = FakeSession([FakeResult(scalar=transacao)])
    try:
        await ignorar_transacao(1, _request(), session, usuario_teste("administrador", {"finance.manage"}))
        raise AssertionError("deveria ter levantado HTTPException")
    except HTTPException as exc:
        assert exc.status_code == 409


async def test_listar_transacoes_retorna_total_real_e_paginacao() -> None:
    transacao = _transacao()
    session = FakeSession([FakeResult(scalar=205), FakeResult(itens=[transacao])])

    resultado = await listar_transacoes(
        session, usuario_teste("administrador", {"finance.view"}), None, limite=100, offset=200
    )

    assert resultado["total"] == 205
    assert resultado["offset"] == 200
    assert resultado["limite"] == 100
    assert resultado["proximo_offset"] is None
    assert len(resultado["itens"]) == 1


def test_importar_extrato_limita_leitura_antes_de_rejeitar_arquivo_grande() -> None:
    class ArquivoGrande:
        filename = "extrato.ofx"

        def __init__(self) -> None:
            self.bytes_lidos: int | None = None

        async def read(self, size: int = -1) -> bytes:
            self.bytes_lidos = size
            return b"x" * size

    arquivo = ArquivoGrande()
    try:
        asyncio.run(
            importar_extrato(
                _request(),
                FakeSession(),
                usuario_teste("administrador", {"finance.manage"}),
                arquivo,  # type: ignore[arg-type]
            )
        )
        raise AssertionError("deveria ter levantado HTTPException")
    except HTTPException as exc:
        assert exc.status_code == 413
    assert arquivo.bytes_lidos == TAMANHO_MAXIMO_OFX + 1


ADMIN = usuario_teste("administrador", {"finance.manage"})


async def test_ignorar_registra_o_motivo_na_auditoria() -> None:
    transacao = _transacao()
    session = FakeSession([FakeResult(scalar=transacao)])

    await ignorar_transacao(1, _request(), session, ADMIN, MotivoInput(motivo="  tarifa duplicada  "))

    evento = session.adicionados[-1]
    assert evento.acao == "ignorar_transacao"
    assert evento.detalhes == {"motivo": "tarifa duplicada"}


async def test_reabrir_devolve_transacao_ignorada_para_pendente() -> None:
    transacao = _transacao(status="ignorada")
    session = FakeSession([FakeResult(scalar=transacao)])

    assert await reabrir_transacao(1, _request(), session, ADMIN) == {"status": "pendente"}
    assert transacao.status == "pendente"


async def test_reabrir_so_vale_para_transacao_ignorada() -> None:
    for status in ("pendente", "conciliada"):
        session = FakeSession([FakeResult(scalar=_transacao(status=status))])
        try:
            await reabrir_transacao(1, _request(), session, ADMIN)
            raise AssertionError("deveria ter levantado HTTPException")
        except HTTPException as exc:
            assert exc.status_code == 409


async def test_desconciliar_libera_a_parcela_e_audita() -> None:
    transacao = _transacao(status="conciliada", parcela_id=42, conciliado_por="alguém")
    session = FakeSession([FakeResult(scalar=transacao)])

    resultado = await desconciliar_transacao(1, _request(), session, ADMIN, MotivoInput(motivo="par errado"))

    assert resultado == {"status": "pendente"}
    assert (transacao.status, transacao.parcela_id, transacao.conciliado_por, transacao.conciliado_em) == (
        "pendente",
        None,
        None,
        None,
    )
    assert session.adicionados[-1].detalhes == {"parcela_id": 42, "motivo": "par errado"}


async def test_desconciliar_exige_transacao_conciliada() -> None:
    session = FakeSession([FakeResult(scalar=_transacao(status="pendente"))])
    try:
        await desconciliar_transacao(1, _request(), session, ADMIN)
        raise AssertionError("deveria ter levantado HTTPException")
    except HTTPException as exc:
        assert exc.status_code == 409


def test_pontuar_valor_exato_no_mesmo_dia_com_descricao_parecida_chega_a_100() -> None:
    hoje = date(2026, 1, 15)
    assert pontuar(Decimal("500"), hoje, "PIX RECEBIDO ACME LTDA", Decimal("500"), hoje, "Honorários Acme") == 100
    assert pontuar(Decimal("500"), hoje, "PIX", Decimal("500"), hoje, "Honorários") == 100  # 70 + 30
    assert pontuar(Decimal("500"), hoje, "PIX", Decimal("500"), date(2026, 1, 14), "x") == 90
    assert pontuar(Decimal("500"), hoje, "PIX", Decimal("500"), date(2026, 1, 12), "x") == 80
    assert pontuar(Decimal("500"), hoje, "PIX", Decimal("500"), date(2026, 1, 5), "x") == 70


def test_pontuar_valor_com_diferenca_pequena_e_candidata_fraca_e_grande_e_descartada() -> None:
    hoje = date(2026, 1, 15)
    assert pontuar(Decimal("500"), hoje, "", Decimal("495"), hoje, "") == 60  # 1% de diferença: 30 + 30
    assert pontuar(Decimal("500"), hoje, "", Decimal("450"), hoje, "") is None  # 10% de diferença


async def test_sugerir_parcelas_ordena_por_pontuacao_e_aponta_ambiguidade() -> None:
    transacao = _transacao(valor=Decimal("500.00"), data=date(2026, 1, 15), descricao="PIX ACME")
    linhas = [
        (11, 1, Decimal("500.00"), date(2026, 1, 12), "Aluguel"),  # exata, 3 dias: 80
        (12, 1, Decimal("500.00"), date(2026, 1, 15), "Honorários Acme"),  # exata, mesmo dia, descrição: 100
        (13, 2, Decimal("500.00"), date(2026, 1, 15), "Outro"),  # exata, mesmo dia: 100
        (14, 1, Decimal("495.00"), date(2026, 1, 15), "Taxa"),  # diferença: 60
        (15, 1, Decimal("100.00"), date(2026, 1, 15), "Longe"),  # descartada
    ]
    session = FakeSession([FakeResult(scalar=transacao), FakeResult(itens=linhas)])

    resultado = await sugerir_parcelas(1, session, usuario_teste("administrador", {"finance.view"}))

    assert [item["parcela_id"] for item in resultado["sugestoes"]] == [12, 13, 11, 14]
    assert [item["pontuacao"] for item in resultado["sugestoes"]] == [100, 100, 80, 60]
    assert resultado["sugestoes"][0]["confianca"] == "alta"
    assert resultado["sugestoes"][3]["diferenca"] == Decimal("-5.00")
    assert resultado["ambigua"] is True


async def test_sugerir_parcelas_so_para_transacao_pendente() -> None:
    session = FakeSession([FakeResult(scalar=_transacao(status="conciliada"))])
    resultado = await sugerir_parcelas(1, session, usuario_teste("administrador", {"finance.view"}))
    assert resultado["sugestoes"] == [] and resultado["ambigua"] is False


def test_resumir_soma_por_status_e_calcula_percentual_sem_contar_ignoradas() -> None:
    linhas = [
        ("conciliada", "credito", 6, Decimal("6000")),
        ("conciliada", "debito", 2, Decimal("800")),
        ("pendente", "credito", 2, Decimal("1200")),
        ("ignorada", "debito", 5, Decimal("50")),
    ]
    r = resumir(linhas, date(2026, 1, 1), date(2026, 1, 31))
    assert r["total"] == 15
    assert r["por_status"]["conciliada"]["quantidade"] == 8
    assert r["por_status"]["conciliada"]["valor"] == Decimal("6800")
    assert r["por_status"]["pendente"]["credito"] == {"quantidade": 2, "valor": Decimal("1200")}
    assert r["percentual_conciliado"] == 80.0  # 8 de 10, ignoradas fora
    assert resumir([], date(2026, 1, 1), date(2026, 1, 31))["percentual_conciliado"] is None


async def test_sugerir_parcelas_filtra_por_valor_na_consulta_antes_do_limite() -> None:
    transacao = _transacao(valor=Decimal("500.00"))
    session = FakeSession([FakeResult(scalar=transacao), FakeResult(itens=[])])

    await sugerir_parcelas(1, session, usuario_teste("administrador", {"finance.view"}))

    consulta = session.executados[1]
    sql = str(consulta.compile(compile_kwargs={"literal_binds": True}))
    assert "BETWEEN" in sql and "490" in sql and "510" in sql
    assert "ORDER BY abs(" in sql and "LIMIT 200" in sql
