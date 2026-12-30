"""Fluxo de caixa projetado (regime de caixa, a partir de hoje).

A projeção parte de um saldo informado pela pessoa (o sistema ainda não guarda
saldo de contas bancárias) e soma, dia a dia, o que ainda está pendente:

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

from fastapi import APIRouter, Query
from sqlalchemy import select

from app.api.financeiro.comum import PREFIXO_FINANCEIRO, SessionDep, ViewDep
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
        entradas = [Decimal(0)] * len(janela)
        saidas = [Decimal(0)] * len(janela)
        for tipo, vencimento, valor in pendencias:
            if tipo not in ("receber", "pagar"):
                continue
            data, valor_cenario = ajustar(
                tipo, vencimento, valor, hoje, cenario, atraso_dias, reducao_pct, antecipacao_dias, aumento_pct
            )
            if data > fim:
                continue
            for indice, (de, ate) in enumerate(janela):
                if de <= data <= ate:
                    if tipo == "receber":
                        entradas[indice] += valor_cenario
                    else:
                        saidas[indice] += valor_cenario
                    break

        saldo = saldo_inicial
        linhas = []
        menor = None
        primeiro_negativo = None
        for (de, ate), entrada, saida in zip(janela, entradas, saidas, strict=True):
            liquido = entrada - saida
            saldo += liquido
            linha = {
                "inicio": de,
                "fim": ate,
                "entradas": entrada,
                "saidas": saida,
                "liquido": liquido,
                "saldo_final": saldo,
                "negativo": saldo < 0,
            }
            linhas.append(linha)
            if menor is None or saldo < menor["valor"]:
                menor = {"valor": saldo, "inicio": de, "fim": ate}
            if saldo < 0 and primeiro_negativo is None:
                primeiro_negativo = {"valor": saldo, "inicio": de, "fim": ate}
        total_entradas, total_saidas = sum(entradas, Decimal(0)), sum(saidas, Decimal(0))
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


@router.get("/fluxo-caixa")
async def obter_fluxo_caixa(
    session: SessionDep,
    usuario: ViewDep,
    dias: Annotated[int, Query(ge=7, le=365)] = 30,
    agrupamento: Agrupamento = "semana",
    saldo_inicial: Annotated[
        Decimal, Query(ge=-LIMITE_VALOR, le=LIMITE_VALOR, max_digits=15, decimal_places=2)
    ] = Decimal(0),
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
    return projetar(
        pendencias, hoje, dias, agrupamento, saldo_inicial, atraso_dias, reducao_pct, antecipacao_dias, aumento_pct
    )
