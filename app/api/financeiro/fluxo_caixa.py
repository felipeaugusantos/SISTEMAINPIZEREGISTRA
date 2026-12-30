"""Fluxo de caixa projetado e realizado (regime de caixa).

O realizado (``/fluxo-caixa/realizado``) soma o que foi efetivamente baixado: parcelas
pagas de lançamentos não cancelados, na data do pagamento (``pago_em``), com o valor pago.
Estorno devolve a parcela a "aberta" e some do realizado. Recebimentos são as entradas e
pagamentos as saídas; o saldo parte do saldo informado para o início do período ou, se não
for informado, da soma dos saldos das contas financeiras ativas naquele dia.

Previsto x realizado (``/fluxo-caixa/previsto-realizado``): o previsto de um período é o valor
das parcelas que *vencem* nele (pagas ou não) e o realizado é o que foi *baixado* nele. A
diferença é realizado menos previsto. Parcela paga depois do vencimento aparece no previsto de
um período e no realizado de outro; por isso o painel também mostra quanto do previsto já
venceu e continua em aberto.

Projetado (a partir de hoje):

A projeção parte do saldo informado pela pessoa ou, se não for informado, da soma dos
saldos atuais das contas financeiras ativas (zero se ainda não há contas) e soma, dia a dia, o que ainda está pendente:

    saldo(d) = saldo_inicial + pendente a receber (data <= d) - pendente a pagar (data <= d)

Regras:
- só entram parcelas em aberto de lançamentos não cancelados; o pendente é o
  valor da parcela menos o que já foi baixado, então baixas feitas não contam de novo;
- parcela vencida e ainda aberta entra na data de referência (hoje), porque a data
  real do pagamento é incerta, e fica contada à parte em ``vencidas``;
- os cenários são hipóteses, não previsão estatística, e só mexem nos recebimentos:
  *conservador* atrasa e reduz, *otimista* antecipa (nunca antes de hoje) e acrescenta;
  os pagamentos ficam como cadastrados;
- recorrências ainda não geradas não entram: o sistema gera os títulos recorrentes
  sob demanda e não guarda a regra.
"""

import calendar
from datetime import date, timedelta
from decimal import ROUND_HALF_EVEN, Decimal
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Query
from sqlalchemy import func, select

from app.api.financeiro.comum import PREFIXO_FINANCEIRO, SessionDep, ViewDep
from app.api.financeiro.contas import _contas_da_organizacao, soma_saldos, variacoes_das_contas
from app.datas import hoje_brasil
from app.models import LancamentoFinanceiro, ParcelaFinanceira

router = APIRouter(prefix=PREFIXO_FINANCEIRO, tags=["financeiro"])

CENTAVOS = Decimal("0.01")
LIMITE_VALOR = Decimal("999999999999.99")
CENARIOS = ("base", "conservador", "otimista")

Agrupamento = Literal["dia", "semana", "mes"]
# (tipo, vencimento, valor pendente)
Pendencia = tuple[str, date, Decimal]


def _arredondar(valor: Decimal) -> Decimal:
    return valor.quantize(CENTAVOS, rounding=ROUND_HALF_EVEN)


def periodos(inicio: date, fim: date, agrupamento: Agrupamento) -> list[tuple[date, date]]:
    """Divide [inicio, fim] em períodos: dias, blocos de 7 dias a partir de hoje ou meses do calendário."""
    resultado: list[tuple[date, date]] = []
    atual = inicio
    while atual <= fim:
        if agrupamento == "dia":
            termino = atual
        elif agrupamento == "semana":
            termino = min(atual + timedelta(days=6), fim)
        else:
            ultimo_dia = calendar.monthrange(atual.year, atual.month)[1]
            termino = min(date(atual.year, atual.month, ultimo_dia), fim)
        resultado.append((atual, termino))
        atual = termino + timedelta(days=1)
    return resultado


def ajustar(
    tipo: str,
    vencimento: date,
    valor: Decimal,
    hoje: date,
    cenario: str,
    atraso_dias: int,
    reducao_pct: Decimal,
    antecipacao_dias: int,
    aumento_pct: Decimal,
) -> tuple[date, Decimal]:
    """Data e valor com que a parcela entra na projeção de um cenário."""
    data = max(vencimento, hoje)
    if tipo == "receber":
        if cenario == "conservador":
            data += timedelta(days=atraso_dias)
            valor = _arredondar(valor * (Decimal(100) - reducao_pct) / Decimal(100))
        elif cenario == "otimista":
            data = max(hoje, data - timedelta(days=antecipacao_dias))
            valor = _arredondar(valor * (Decimal(100) + aumento_pct) / Decimal(100))
    return data, valor


def projetar(
    pendencias: list[Pendencia],
    hoje: date,
    dias: int,
    agrupamento: Agrupamento,
    saldo_inicial: Decimal,
    atraso_dias: int = 15,
    reducao_pct: Decimal = Decimal(10),
    antecipacao_dias: int = 7,
    aumento_pct: Decimal = Decimal(5),
) -> dict:
    fim = hoje + timedelta(days=dias)
    janela = periodos(hoje, fim, agrupamento)

    vencidas = {"receber": [0, Decimal(0)], "pagar": [0, Decimal(0)]}
    for tipo, vencimento, valor in pendencias:
        if vencimento < hoje and tipo in vencidas:
            vencidas[tipo][0] += 1
            vencidas[tipo][1] += valor

    cenarios: dict[str, dict] = {}
    for cenario in CENARIOS:
        # Entradas e saídas por dia: o saldo mínimo e o alerta de saldo negativo precisam
        # ser medidos dia a dia, senão um recebimento no fim da semana "cobre" um pagamento
        # do começo dela e o agrupamento esconderia a falta de caixa.
        entradas_dia: dict[date, Decimal] = {}
        saidas_dia: dict[date, Decimal] = {}
        for tipo, vencimento, valor in pendencias:
            if tipo not in ("receber", "pagar"):
                continue
            data, valor_cenario = ajustar(
                tipo, vencimento, valor, hoje, cenario, atraso_dias, reducao_pct, antecipacao_dias, aumento_pct
            )
            if data > fim:
                continue
            destino = entradas_dia if tipo == "receber" else saidas_dia
            destino[data] = destino.get(data, Decimal(0)) + valor_cenario

        saldo = saldo_inicial
        linhas = []
        menor = None
        primeiro_negativo = None
        total_entradas = total_saidas = Decimal(0)
        for de, ate in janela:
            entrada = saida = Decimal(0)
            saldo_minimo = None
            dia = de
            while dia <= ate:
                entrada += entradas_dia.get(dia, Decimal(0))
                saida += saidas_dia.get(dia, Decimal(0))
                saldo += entradas_dia.get(dia, Decimal(0)) - saidas_dia.get(dia, Decimal(0))
                if saldo_minimo is None or saldo < saldo_minimo:
                    saldo_minimo = saldo
                if menor is None or saldo < menor["valor"]:
                    menor = {"valor": saldo, "inicio": dia, "fim": dia}
                if saldo < 0 and primeiro_negativo is None:
                    primeiro_negativo = {"valor": saldo, "inicio": dia, "fim": dia}
                dia += timedelta(days=1)
            total_entradas += entrada
            total_saidas += saida
            linhas.append(
                {
                    "inicio": de,
                    "fim": ate,
                    "entradas": entrada,
                    "saidas": saida,
                    "liquido": entrada - saida,
                    "saldo_final": saldo,
                    "saldo_minimo": saldo_minimo,
                    "negativo": saldo_minimo < 0,
                }
            )
        cenarios[cenario] = {
            "periodos": linhas,
            "totais": {
                "entradas": total_entradas,
                "saidas": total_saidas,
                "liquido": total_entradas - total_saidas,
                "saldo_final": saldo,
            },
            "menor_saldo": menor,
            "primeiro_saldo_negativo": primeiro_negativo,
        }

    return {
        "referencia": hoje,
        "fim": fim,
        "dias": dias,
        "agrupamento": agrupamento,
        "saldo_inicial": saldo_inicial,
        "parametros": {
            "atraso_dias": atraso_dias,
            "reducao_pct": reducao_pct,
            "antecipacao_dias": antecipacao_dias,
            "aumento_pct": aumento_pct,
        },
        "total_parcelas": len(pendencias),
        "vencidas": {
            tipo: {"quantidade": quantidade, "valor": valor} for tipo, (quantidade, valor) in vencidas.items()
        },
        "cenarios": cenarios,
    }


# (tipo, data do pagamento, valor pago)
Baixa = tuple[str, date, Decimal]


def realizar(
    baixas: list[Baixa],
    inicio: date,
    fim: date,
    agrupamento: Agrupamento,
    saldo_inicial: Decimal,
    variacoes: list[tuple[date, Decimal]] | None = None,
) -> dict:
    """Fluxo de caixa realizado: entradas e saídas efetivas por período, com saldo acumulado.

    ``variacoes`` são mudanças de saldo que não são baixas (saldo inicial de conta aberta no
    período, ajustes, transferências): entram no saldo acumulado, não em entradas nem saídas.
    """
    janela = periodos(inicio, fim, agrupamento)
    outras = [Decimal(0)] * len(janela)
    for data, valor in variacoes or []:
        for indice, (de, ate) in enumerate(janela):
            if de <= data <= ate:
                outras[indice] += valor
                break
    entradas = [Decimal(0)] * len(janela)
    saidas = [Decimal(0)] * len(janela)
    quantidade = {"receber": 0, "pagar": 0}
    for tipo, pago_em, valor in baixas:
        if tipo not in quantidade or not inicio <= pago_em <= fim:
            continue
        for indice, (de, ate) in enumerate(janela):
            if de <= pago_em <= ate:
                if tipo == "receber":
                    entradas[indice] += valor
                else:
                    saidas[indice] += valor
                quantidade[tipo] += 1
                break

    saldo = saldo_inicial
    linhas = []
    for (de, ate), entrada, saida, outra in zip(janela, entradas, saidas, outras, strict=True):
        saldo += entrada - saida + outra
        linhas.append(
            {
                "inicio": de,
                "fim": ate,
                "entradas": entrada,
                "saidas": saida,
                "liquido": entrada - saida,
                "outras_variacoes": outra,
                "saldo_final": saldo,
                "negativo": saldo < 0,
            }
        )
    total_entradas, total_saidas = sum(entradas, Decimal(0)), sum(saidas, Decimal(0))
    return {
        "inicio": inicio,
        "fim": fim,
        "agrupamento": agrupamento,
        "saldo_inicial": saldo_inicial,
        "quantidade": quantidade,
        "periodos": linhas,
        "totais": {
            "entradas": total_entradas,
            "saidas": total_saidas,
            "liquido": total_entradas - total_saidas,
            "outras_variacoes": sum(outras, Decimal(0)),
            "saldo_final": saldo,
        },
    }


Previsto = tuple[str, date, Decimal]  # (tipo, vencimento, valor da parcela)


def _percentual(realizado: Decimal, previsto: Decimal) -> Decimal | None:
    """Quanto do previsto se realizou, em %. Sem previsto não há o que comparar."""
    if previsto == 0:
        return None
    return (realizado * 100 / previsto).quantize(Decimal("0.1"), rounding=ROUND_HALF_EVEN)


def comparar(previstos: list[Previsto], baixas: list[Baixa], inicio: date, fim: date, agrupamento: Agrupamento) -> dict:
    """Previsto (vencimentos) x realizado (baixas) por período, por tipo, com a diferença."""
    janela = periodos(inicio, fim, agrupamento)
    zero = Decimal(0)
    campos = ("previsto_entradas", "previsto_saidas", "realizado_entradas", "realizado_saidas")
    linhas = [{campo: zero for campo in campos} for _ in janela]

    def somar(itens: list[tuple[str, date, Decimal]], entradas: str, saidas: str) -> None:
        for tipo, data, valor in itens:
            if tipo not in ("receber", "pagar") or not inicio <= data <= fim:
                continue
            for indice, (de, ate) in enumerate(janela):
                if de <= data <= ate:
                    linhas[indice][entradas if tipo == "receber" else saidas] += valor
                    break

    somar(previstos, "previsto_entradas", "previsto_saidas")
    somar(baixas, "realizado_entradas", "realizado_saidas")

    def completar(linha: dict) -> dict:
        previsto = linha["previsto_entradas"] - linha["previsto_saidas"]
        realizado = linha["realizado_entradas"] - linha["realizado_saidas"]
        return {
            **linha,
            "resultado_previsto": previsto,
            "resultado_realizado": realizado,
            "diferenca": realizado - previsto,
            "execucao_entradas_pct": _percentual(linha["realizado_entradas"], linha["previsto_entradas"]),
            "execucao_saidas_pct": _percentual(linha["realizado_saidas"], linha["previsto_saidas"]),
        }

    resultado = [
        {"inicio": de, "fim": ate, **completar(linha)} for (de, ate), linha in zip(janela, linhas, strict=True)
    ]
    totais = completar({campo: sum((linha[campo] for linha in linhas), zero) for campo in campos})
    return {"inicio": inicio, "fim": fim, "agrupamento": agrupamento, "periodos": resultado, "totais": totais}


@router.get("/fluxo-caixa/previsto-realizado")
async def obter_previsto_realizado(
    session: SessionDep,
    usuario: ViewDep,
    inicio: date | None = None,
    fim: date | None = None,
    agrupamento: Agrupamento = "mes",
) -> dict:
    hoje = hoje_brasil()
    fim = fim or hoje
    inicio = inicio or fim.replace(day=1)
    if inicio > fim:
        raise HTTPException(422, "A data inicial não pode ser depois da final")
    if (fim - inicio).days > 366:
        raise HTTPException(422, "O período do previsto x realizado é de no máximo 366 dias")
    base = (
        ParcelaFinanceira.organizacao_id == usuario.organizacao_id,
        LancamentoFinanceiro.organizacao_id == usuario.organizacao_id,
        LancamentoFinanceiro.status != "cancelado",
    )
    previstos = [
        (tipo, vencimento, Decimal(valor))
        for tipo, vencimento, valor in (
            await session.execute(
                select(LancamentoFinanceiro.tipo, ParcelaFinanceira.vencimento, ParcelaFinanceira.valor)
                .join(LancamentoFinanceiro, LancamentoFinanceiro.id == ParcelaFinanceira.lancamento_id)
                .where(*base, ParcelaFinanceira.vencimento >= inicio, ParcelaFinanceira.vencimento <= fim)
            )
        ).all()
    ]
    baixas = [
        (tipo, pago_em, Decimal(valor))
        for tipo, pago_em, valor in (
            await session.execute(
                select(LancamentoFinanceiro.tipo, ParcelaFinanceira.pago_em, ParcelaFinanceira.valor_pago)
                .join(LancamentoFinanceiro, LancamentoFinanceiro.id == ParcelaFinanceira.lancamento_id)
                .where(
                    *base,
                    ParcelaFinanceira.status == "paga",
                    ParcelaFinanceira.pago_em.is_not(None),
                    ParcelaFinanceira.pago_em >= inicio,
                    ParcelaFinanceira.pago_em <= fim,
                )
            )
        ).all()
        if valor is not None
    ]
    # Do previsto do período, o que já venceu e continua em aberto (explica parte da diferença).
    em_aberto = {"receber": {"quantidade": 0, "valor": Decimal(0)}, "pagar": {"quantidade": 0, "valor": Decimal(0)}}
    vencidas = (
        await session.execute(
            select(
                LancamentoFinanceiro.tipo,
                func.count(ParcelaFinanceira.id),
                func.coalesce(func.sum(ParcelaFinanceira.valor - ParcelaFinanceira.valor_pago), 0),
            )
            .join(LancamentoFinanceiro, LancamentoFinanceiro.id == ParcelaFinanceira.lancamento_id)
            .where(
                *base,
                ParcelaFinanceira.status == "aberta",
                ParcelaFinanceira.vencimento >= inicio,
                ParcelaFinanceira.vencimento <= min(fim, hoje - timedelta(days=1)),
            )
            .group_by(LancamentoFinanceiro.tipo)
        )
    ).all()
    for tipo, quantidade, valor in vencidas:
        if tipo in em_aberto:
            em_aberto[tipo] = {"quantidade": int(quantidade), "valor": Decimal(valor)}
    resultado = comparar(previstos, baixas, inicio, fim, agrupamento)
    resultado["vencido_em_aberto"] = em_aberto
    return resultado


@router.get("/fluxo-caixa/realizado")
async def obter_fluxo_caixa_realizado(
    session: SessionDep,
    usuario: ViewDep,
    inicio: date | None = None,
    fim: date | None = None,
    agrupamento: Agrupamento = "semana",
    saldo_inicial: Annotated[
        Decimal | None, Query(ge=-LIMITE_VALOR, le=LIMITE_VALOR, max_digits=15, decimal_places=2)
    ] = None,
) -> dict:
    hoje = hoje_brasil()
    fim = fim or hoje
    inicio = inicio or fim.replace(day=1)
    if inicio > fim:
        raise HTTPException(422, "A data inicial não pode ser depois da final")
    if (fim - inicio).days > 366:
        raise HTTPException(422, "O período do fluxo realizado é de no máximo 366 dias")
    linhas = (
        await session.execute(
            select(LancamentoFinanceiro.tipo, ParcelaFinanceira.pago_em, ParcelaFinanceira.valor_pago)
            .join(LancamentoFinanceiro, LancamentoFinanceiro.id == ParcelaFinanceira.lancamento_id)
            .where(
                ParcelaFinanceira.organizacao_id == usuario.organizacao_id,
                LancamentoFinanceiro.organizacao_id == usuario.organizacao_id,
                LancamentoFinanceiro.status != "cancelado",
                ParcelaFinanceira.status == "paga",
                ParcelaFinanceira.pago_em.is_not(None),
                ParcelaFinanceira.pago_em >= inicio,
                ParcelaFinanceira.pago_em <= fim,
            )
        )
    ).all()
    baixas = [(tipo, pago_em, Decimal(valor)) for tipo, pago_em, valor in linhas if valor is not None]
    origem, contas, sem_conta = "informado", 0, None
    if saldo_inicial is None:
        # Saldo das contas no dia anterior ao início do período.
        saldo_inicial, contas = await soma_saldos(session, usuario.organizacao_id, inicio - timedelta(days=1))
        origem = "contas" if contas else "informado"
        if contas:
            quantidade, valor = (
                await session.execute(
                    select(func.count(ParcelaFinanceira.id), func.coalesce(func.sum(ParcelaFinanceira.valor_pago), 0))
                    .join(LancamentoFinanceiro, LancamentoFinanceiro.id == ParcelaFinanceira.lancamento_id)
                    .where(
                        ParcelaFinanceira.organizacao_id == usuario.organizacao_id,
                        LancamentoFinanceiro.status != "cancelado",
                        ParcelaFinanceira.status == "paga",
                        ParcelaFinanceira.conta_id.is_(None),
                        ParcelaFinanceira.pago_em >= inicio,
                        ParcelaFinanceira.pago_em <= fim,
                    )
                )
            ).one()
            sem_conta = {"quantidade": int(quantidade), "valor": Decimal(valor)}
    variacoes = None
    if origem == "contas":
        ativas = await _contas_da_organizacao(session, usuario.organizacao_id, apenas_ativas=True)
        variacoes = await variacoes_das_contas(session, usuario.organizacao_id, inicio, fim, ativas)
    resultado = realizar(baixas, inicio, fim, agrupamento, saldo_inicial, variacoes)
    resultado.update({"saldo_origem": origem, "contas_consideradas": contas, "baixas_sem_conta": sem_conta})
    return resultado


@router.get("/fluxo-caixa")
async def obter_fluxo_caixa(
    session: SessionDep,
    usuario: ViewDep,
    dias: Annotated[int, Query(ge=7, le=365)] = 30,
    agrupamento: Agrupamento = "semana",
    saldo_inicial: Annotated[
        Decimal | None, Query(ge=-LIMITE_VALOR, le=LIMITE_VALOR, max_digits=15, decimal_places=2)
    ] = None,
    atraso_dias: Annotated[int, Query(ge=0, le=180)] = 15,
    reducao_pct: Annotated[Decimal, Query(ge=0, le=100, max_digits=5, decimal_places=2)] = Decimal(10),
    antecipacao_dias: Annotated[int, Query(ge=0, le=90)] = 7,
    aumento_pct: Annotated[Decimal, Query(ge=0, le=100, max_digits=5, decimal_places=2)] = Decimal(5),
) -> dict:
    hoje = hoje_brasil()
    # Busca além do fim da janela porque o cenário otimista antecipa recebimentos.
    limite = hoje + timedelta(days=dias + antecipacao_dias)
    linhas = (
        await session.execute(
            select(
                LancamentoFinanceiro.tipo,
                ParcelaFinanceira.vencimento,
                ParcelaFinanceira.valor - ParcelaFinanceira.valor_pago,
            )
            .join(LancamentoFinanceiro, LancamentoFinanceiro.id == ParcelaFinanceira.lancamento_id)
            .where(
                ParcelaFinanceira.organizacao_id == usuario.organizacao_id,
                LancamentoFinanceiro.organizacao_id == usuario.organizacao_id,
                LancamentoFinanceiro.status != "cancelado",
                ParcelaFinanceira.status == "aberta",
                ParcelaFinanceira.vencimento <= limite,
            )
        )
    ).all()
    pendencias = [
        (tipo, vencimento, Decimal(pendente)) for tipo, vencimento, pendente in linhas if Decimal(pendente) > 0
    ]
    origem, contas = "informado", 0
    if saldo_inicial is None:
        saldo_inicial, contas = await soma_saldos(session, usuario.organizacao_id, hoje)
        origem = "contas" if contas else "informado"
    resultado = projetar(
        pendencias, hoje, dias, agrupamento, saldo_inicial, atraso_dias, reducao_pct, antecipacao_dias, aumento_pct
    )
    resultado.update({"saldo_origem": origem, "contas_consideradas": contas})
    return resultado
