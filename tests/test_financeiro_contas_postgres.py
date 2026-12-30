"""Ciclo das contas financeiras contra o Postgres real.

O saldo é calculado em SQL (baixas somadas com sinal, movimentos, filtro pela data do saldo
inicial), o que os testes com FakeSession não exercitam. Mesmo padrão dos outros testes
*_postgres: engine próprio, transação externa sempre desfeita no final.
"""

from datetime import date
from decimal import Decimal

import pytest
from fastapi import HTTPException
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from starlette.requests import Request

import app.api.financeiro.contas as contas
from app.api.financeiro import BaixaCreate, Justificativa, baixar, estornar
from app.api.financeiro.contas import (
    AjusteCreate,
    ContaCreate,
    ContaUpdate,
    TransferenciaCreate,
    ajustar_saldo,
    atualizar_conta,
    criar_conta,
    extrato_da_conta,
    listar_contas,
    soma_saldos,
    transferir,
    variacoes_das_contas,
)
from app.models import FormaPagamentoFinanceira, LancamentoFinanceiro, ParcelaFinanceira
from app.settings import get_settings
from tests.conftest import usuario_teste

D = Decimal
HOJE = date(2026, 11, 30)


def _sessao(conexao) -> AsyncSession:
    return AsyncSession(bind=conexao, join_transaction_mode="create_savepoint", expire_on_commit=False)


def _request() -> Request:
    return Request({"type": "http", "method": "POST", "headers": [], "client": ("127.0.0.1", 50000)})


async def _usuario(conexao, org: int, sufixo: str):
    """Usuário real: a auditoria tem chave estrangeira para usuarios_operacoes."""
    usuario_id = (
        await conexao.execute(
            text(
                "INSERT INTO usuarios_operacoes (nome, usuario, email, senha_hash, organizacao_id) "
                "VALUES ('Financeiro Teste', :u, :e, 'x', :org) RETURNING id"
            ),
            {"u": f"contas-{sufixo}", "e": f"contas-{sufixo}@example.test", "org": org},
        )
    ).scalar_one()
    usuario = usuario_teste()
    object.__setattr__(usuario, "organizacao_id", org)
    object.__setattr__(usuario, "id", usuario_id)
    return usuario


async def _parcela(session: AsyncSession, org: int, tipo: str, valor: str, descricao: str) -> int:
    lancamento = LancamentoFinanceiro(
        organizacao_id=org,
        tipo=tipo,
        descricao=descricao,
        competencia=date(2026, 10, 1),
        valor_total=D(valor),
        criado_por="teste",
    )
    session.add(lancamento)
    await session.flush()
    parcela = ParcelaFinanceira(
        organizacao_id=org,
        lancamento_id=lancamento.id,
        numero=1,
        vencimento=date(2026, 10, 10),
        valor=D(valor),
    )
    session.add(parcela)
    await session.flush()
    return parcela.id


async def test_ciclo_conta_baixa_transferencia_ajuste_e_estorno(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(contas, "hoje_brasil", lambda: HOJE)
    engine = create_async_engine(get_settings().database_url)
    try:
        async with engine.connect() as conexao:
            transacao = await conexao.begin()
            try:
                org = (await conexao.execute(text("SELECT id FROM organizacoes ORDER BY id LIMIT 1"))).scalar_one()
                usuario = await _usuario(conexao, org, "ciclo")
                base = _sessao(conexao)
                forma = FormaPagamentoFinanceira(organizacao_id=org, nome="PIX contas teste")
                base.add(forma)
                receber = await _parcela(base, org, "receber", "500.00", "Honorários")
                pagar = await _parcela(base, org, "pagar", "300.00", "Energia")
                forma_id = forma.id

                a = await criar_conta(
                    ContaCreate(nome="Itaú", saldo_inicial=D("1000"), data_saldo_inicial=date(2026, 10, 1)),
                    _request(),
                    _sessao(conexao),
                    usuario,
                )
                b = await criar_conta(
                    ContaCreate(
                        nome="Caixa", tipo="caixa", saldo_inicial=D("200"), data_saldo_inicial=date(2026, 10, 1)
                    ),
                    _request(),
                    _sessao(conexao),
                    usuario,
                )
                with pytest.raises(HTTPException) as repetida:
                    await criar_conta(ContaCreate(nome="itaú"), _request(), _sessao(conexao), usuario)
                assert repetida.value.status_code == 409  # nome repetido, sem distinguir maiúsculas

                # Baixas na conta A: +500 e -300.
                await baixar(
                    receber,
                    BaixaCreate(
                        valor_pago=D("500"), pago_em=date(2026, 10, 10), forma_pagamento_id=forma_id, conta_id=a["id"]
                    ),
                    _request(),
                    _sessao(conexao),
                    usuario,
                )
                await baixar(
                    pagar,
                    BaixaCreate(
                        valor_pago=D("300"), pago_em=date(2026, 10, 12), forma_pagamento_id=forma_id, conta_id=a["id"]
                    ),
                    _request(),
                    _sessao(conexao),
                    usuario,
                )
                # Transferência A -> B de 400 e ajuste de -50 em A.
                await transferir(
                    TransferenciaCreate(origem_id=a["id"], destino_id=b["id"], valor=D("400"), data=date(2026, 10, 15)),
                    _request(),
                    _sessao(conexao),
                    usuario,
                )
                await ajustar_saldo(
                    a["id"],
                    AjusteCreate(valor=D("-50"), data=date(2026, 10, 20), motivo="tarifa não lançada"),
                    _request(),
                    _sessao(conexao),
                    usuario,
                )

                lista = await listar_contas(_sessao(conexao), usuario)
                saldos = {c["nome"]: c["saldo_atual"] for c in lista["itens"]}
                assert saldos == {"Caixa": D("600"), "Itaú": D("750")}  # A: 1000+500-300-400-50; B: 200+400
                assert lista["saldo_total"] == D("1350") and lista["contas_ativas"] == 2

                # Saldo em datas anteriores: antes de qualquer movimento, e entre a baixa e a transferência.
                assert await soma_saldos(_sessao(conexao), org, date(2026, 10, 9)) == (D("1200"), 2)
                assert (await soma_saldos(_sessao(conexao), org, date(2026, 10, 14)))[0] == D("1400")

                # Extrato da conta A no período, com saldo acumulado.
                extrato = await extrato_da_conta(
                    a["id"], _sessao(conexao), usuario, date(2026, 10, 1), date(2026, 11, 30)
                )
                assert [(i["tipo"], i["valor"], i["saldo_apos"]) for i in extrato["itens"]] == [
                    ("recebimento", D("500"), D("1500")),
                    ("pagamento", D("-300"), D("1200")),
                    ("transferencia", D("-400"), D("800")),
                    ("ajuste", D("-50"), D("750")),
                ]
                assert extrato["saldo_anterior"] == D("1000") and extrato["totais"]["saldo_final"] == D("750")

                # Variações que não são baixas (para o fluxo realizado): saldo inicial, transferência e ajuste.
                ativas = await contas._contas_da_organizacao(_sessao(conexao), org, True)
                todas = await variacoes_das_contas(_sessao(conexao), org, date(2026, 10, 1), HOJE, ativas)
                assert sorted(todas) == sorted(
                    [
                        (date(2026, 10, 1), D("1000")),
                        (date(2026, 10, 1), D("200")),
                        (date(2026, 10, 15), D("-400")),
                        (date(2026, 10, 15), D("400")),
                        (date(2026, 10, 20), D("-50")),
                    ]
                )
                # Abertura antes do início do período: o saldo inicial deixa de ser uma variação.
                depois = await variacoes_das_contas(_sessao(conexao), org, date(2026, 10, 2), HOJE, ativas)
                assert sorted(depois) == sorted(
                    [(date(2026, 10, 15), D("-400")), (date(2026, 10, 15), D("400")), (date(2026, 10, 20), D("-50"))]
                )

                # Estornar o recebimento tira os 500 do saldo de A, sozinho.
                await estornar(
                    receber, Justificativa(motivo="Baixa lançada por engano"), _request(), _sessao(conexao), usuario
                )
                assert (await soma_saldos(_sessao(conexao), org, HOJE))[0] == D("850")

                # Conta desativada sai da soma e não aceita novas baixas.
                await atualizar_conta(b["id"], ContaUpdate(ativa=False), _request(), _sessao(conexao), usuario)
                assert await soma_saldos(_sessao(conexao), org, HOJE) == (D("250"), 1)
                with pytest.raises(HTTPException) as inativa:
                    await baixar(
                        receber,
                        BaixaCreate(
                            valor_pago=D("500"),
                            pago_em=date(2026, 11, 1),
                            forma_pagamento_id=forma_id,
                            conta_id=b["id"],
                        ),
                        _request(),
                        _sessao(conexao),
                        usuario,
                    )
                assert inativa.value.status_code == 422
            finally:
                await transacao.rollback()
    finally:
        await engine.dispose()


async def test_baixa_antes_do_saldo_inicial_e_recusada_e_sem_conta_nao_entra_no_saldo(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(contas, "hoje_brasil", lambda: HOJE)
    engine = create_async_engine(get_settings().database_url)
    try:
        async with engine.connect() as conexao:
            transacao = await conexao.begin()
            try:
                org = (await conexao.execute(text("SELECT id FROM organizacoes ORDER BY id LIMIT 1"))).scalar_one()
                usuario = await _usuario(conexao, org, "saldo-inicial")
                base = _sessao(conexao)
                forma = FormaPagamentoFinanceira(organizacao_id=org, nome="PIX contas teste 2")
                base.add(forma)
                p1 = await _parcela(base, org, "receber", "100.00", "A")
                p2 = await _parcela(base, org, "receber", "70.00", "B")
                forma_id = forma.id
                conta = await criar_conta(
                    ContaCreate(nome="Conta nova", saldo_inicial=D("10"), data_saldo_inicial=date(2026, 11, 1)),
                    _request(),
                    _sessao(conexao),
                    usuario,
                )
                with pytest.raises(HTTPException) as antes:
                    await baixar(
                        p1,
                        BaixaCreate(
                            valor_pago=D("100"),
                            pago_em=date(2026, 10, 31),
                            forma_pagamento_id=forma_id,
                            conta_id=conta["id"],
                        ),
                        _request(),
                        _sessao(conexao),
                        usuario,
                    )
                assert antes.value.status_code == 422
                with pytest.raises(HTTPException) as de_outra_org:
                    await baixar(
                        p1,
                        BaixaCreate(
                            valor_pago=D("100"), pago_em=date(2026, 11, 5), forma_pagamento_id=forma_id, conta_id=999999
                        ),
                        _request(),
                        _sessao(conexao),
                        usuario,
                    )
                assert de_outra_org.value.status_code == 404

                # Baixa sem conta: a parcela fica paga, mas nenhum saldo de conta muda.
                await baixar(
                    p2,
                    BaixaCreate(valor_pago=D("70"), pago_em=date(2026, 11, 5), forma_pagamento_id=forma_id),
                    _request(),
                    _sessao(conexao),
                    usuario,
                )
                assert (await soma_saldos(_sessao(conexao), org, HOJE))[0] == D("10")
            finally:
                await transacao.rollback()
    finally:
        await engine.dispose()


async def test_previsto_realizado_contra_o_banco(monkeypatch: pytest.MonkeyPatch) -> None:
    import app.api.financeiro.fluxo_caixa as fluxo

    monkeypatch.setattr(fluxo, "hoje_brasil", lambda: HOJE)
    engine = create_async_engine(get_settings().database_url)
    try:
        async with engine.connect() as conexao:
            transacao = await conexao.begin()
            try:
                org = (await conexao.execute(text("SELECT id FROM organizacoes ORDER BY id LIMIT 1"))).scalar_one()
                usuario = await _usuario(conexao, org, "prev-real")
                base = _sessao(conexao)
                forma = FormaPagamentoFinanceira(organizacao_id=org, nome="PIX prev-real")
                base.add(forma)
                paga = await _parcela(base, org, "receber", "1000.00", "Honorários pagos")
                await _parcela(base, org, "receber", "400.00", "Honorários vencidos")  # vence 10/10, não paga
                saida = await _parcela(base, org, "pagar", "300.00", "Energia")
                forma_id = forma.id
                await baixar(
                    paga,
                    BaixaCreate(valor_pago=D("1000"), pago_em=date(2026, 10, 10), forma_pagamento_id=forma_id),
                    _request(),
                    _sessao(conexao),
                    usuario,
                )
                await baixar(
                    saida,
                    BaixaCreate(valor_pago=D("300"), pago_em=date(2026, 10, 20), forma_pagamento_id=forma_id),
                    _request(),
                    _sessao(conexao),
                    usuario,
                )

                r = await fluxo.obter_previsto_realizado(
                    _sessao(conexao), usuario, date(2026, 10, 1), date(2026, 10, 31), "mes"
                )
                [mes] = r["periodos"]
                # Os dados do banco de teste podem ter outras parcelas: confere o que criamos como mínimo.
                assert mes["previsto_entradas"] >= D("1400") and mes["realizado_entradas"] >= D("1000")
                assert mes["previsto_saidas"] >= D("300") and mes["realizado_saidas"] >= D("300")
                assert r["vencido_em_aberto"]["receber"]["valor"] >= D("400")
                assert r["vencido_em_aberto"]["receber"]["quantidade"] >= 1
                # Período futuro: nada venceu ainda, então não há vencido em aberto.
                futuro = await fluxo.obter_previsto_realizado(
                    _sessao(conexao), usuario, date(2026, 12, 15), date(2026, 12, 31), "semana"
                )
                assert futuro["vencido_em_aberto"]["pagar"]["quantidade"] == 0
            finally:
                await transacao.rollback()
    finally:
        await engine.dispose()
