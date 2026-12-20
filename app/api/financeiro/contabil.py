from datetime import date
from decimal import Decimal
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, Request
from sqlalchemy import case, func, select

from app.api.financeiro.comum import (
    PREFIXO_FINANCEIRO,
    LeadsManageDep,
    ManageDep,
    SessionDep,
    ViewDep,
    _auditar,
)
from app.api.financeiro.schemas import PlanoContasCreate
from app.models import (
    LancamentoFinanceiro,
    ParcelaFinanceira,
    PlanoContas,
)
from app.plano_contas import CONTAS_PADRAO, montar_dre

router = APIRouter(prefix=PREFIXO_FINANCEIRO, tags=["financeiro"])


@router.get("/plano-contas")
async def listar_plano_contas(session: SessionDep, usuario: ViewDep) -> dict:
    contas = (
        (
            await session.execute(
                select(PlanoContas)
                .where(PlanoContas.organizacao_id == usuario.organizacao_id, PlanoContas.ativo.is_(True))
                .order_by(PlanoContas.codigo)
            )
        )
        .scalars()
        .all()
    )
    return {
        "itens": [
            {
                "id": c.id,
                "codigo": c.codigo,
                "nome": c.nome,
                "natureza": c.natureza,
                "grupo_dre": c.grupo_dre,
                "conta_pai_id": c.conta_pai_id,
            }
            for c in contas
        ]
    }


@router.post("/plano-contas", status_code=201)
async def criar_conta_plano(
    dados: PlanoContasCreate, request: Request, session: SessionDep, usuario: ManageDep
) -> dict:
    existente = (
        await session.execute(
            select(PlanoContas.id).where(
                PlanoContas.organizacao_id == usuario.organizacao_id, PlanoContas.codigo == dados.codigo
            )
        )
    ).scalar_one_or_none()
    if existente:
        raise HTTPException(409, "Já existe uma conta com esse código")
    if dados.conta_pai_id:
        pai = (
            await session.execute(
                select(PlanoContas.id).where(
                    PlanoContas.id == dados.conta_pai_id, PlanoContas.organizacao_id == usuario.organizacao_id
                )
            )
        ).scalar_one_or_none()
        if not pai:
            raise HTTPException(404, "Conta pai não encontrada")
    conta = PlanoContas(
        organizacao_id=usuario.organizacao_id,
        conta_pai_id=dados.conta_pai_id,
        codigo=dados.codigo.strip(),
        nome=dados.nome.strip(),
        natureza=dados.natureza,
        grupo_dre=dados.grupo_dre,
    )
    session.add(conta)
    await session.flush()
    _auditar(session, request, usuario, "criar_conta_pc", f"plano-contas:{conta.id}", {"codigo": conta.codigo})
    await session.commit()
    return {"id": conta.id, "codigo": conta.codigo}


@router.post("/plano-contas/seed-padrao", status_code=201)
async def semear_plano_contas_padrao(request: Request, session: SessionDep, usuario: ManageDep) -> dict:
    """Cria o conjunto padrão de contas (app.plano_contas.CONTAS_PADRAO) --
    idempotente: só cria os códigos que ainda não existem para a organização,
    nunca sobrescreve o que já foi customizado."""
    existentes = set(
        (await session.execute(select(PlanoContas.codigo).where(PlanoContas.organizacao_id == usuario.organizacao_id)))
        .scalars()
        .all()
    )
    criadas = 0
    for codigo, nome, natureza, grupo_dre in CONTAS_PADRAO:
        if codigo in existentes:
            continue
        session.add(
            PlanoContas(
                organizacao_id=usuario.organizacao_id,
                codigo=codigo,
                nome=nome,
                natureza=natureza,
                grupo_dre=grupo_dre,
            )
        )
        criadas += 1
    _auditar(session, request, usuario, "seed_plano_contas", "plano-contas:seed", {"criadas": criadas})
    await session.commit()
    return {"criadas": criadas}


@router.get("/dre")
async def obter_dre(
    session: SessionDep,
    usuario: ViewDep,
    competencia_de: Annotated[date, Query()],
    competencia_ate: Annotated[date, Query()],
) -> dict:
    if competencia_ate < competencia_de:
        raise HTTPException(422, "competencia_ate não pode ser anterior a competencia_de")
    linhas = (
        await session.execute(
            select(
                PlanoContas.grupo_dre,
                LancamentoFinanceiro.tipo,
                func.coalesce(func.sum(LancamentoFinanceiro.valor_total), 0),
            )
            .join(PlanoContas, PlanoContas.id == LancamentoFinanceiro.conta_contabil_id)
            .where(
                LancamentoFinanceiro.organizacao_id == usuario.organizacao_id,
                LancamentoFinanceiro.status != "cancelado",
                LancamentoFinanceiro.competencia >= competencia_de,
                LancamentoFinanceiro.competencia <= competencia_ate,
            )
            .group_by(PlanoContas.grupo_dre, LancamentoFinanceiro.tipo)
        )
    ).all()
    totais_por_grupo: dict[str, tuple[Decimal, Decimal]] = {}
    for grupo, tipo, total in linhas:
        receitas, despesas = totais_por_grupo.get(grupo, (Decimal("0"), Decimal("0")))
        if tipo == "receber":
            receitas += Decimal(total)
        else:
            despesas += Decimal(total)
        totais_por_grupo[grupo] = (receitas, despesas)

    valor_sem_classificacao = (
        await session.execute(
            select(func.coalesce(func.sum(LancamentoFinanceiro.valor_total), 0)).where(
                LancamentoFinanceiro.organizacao_id == usuario.organizacao_id,
                LancamentoFinanceiro.status != "cancelado",
                LancamentoFinanceiro.conta_contabil_id.is_(None),
                LancamentoFinanceiro.competencia >= competencia_de,
                LancamentoFinanceiro.competencia <= competencia_ate,
            )
        )
    ).scalar_one()

    resultado = montar_dre(
        competencia_de=competencia_de,
        competencia_ate=competencia_ate,
        totais_por_grupo=totais_por_grupo,
        valor_sem_classificacao=Decimal(valor_sem_classificacao),
    )
    return {
        "competencia_de": resultado.competencia_de,
        "competencia_ate": resultado.competencia_ate,
        "linhas": [
            {
                "grupo": linha.grupo,
                "receitas": str(linha.receitas),
                "despesas": str(linha.despesas),
                "saldo": str(linha.saldo),
            }
            for linha in resultado.linhas
        ],
        "receita_bruta": str(resultado.receita_bruta),
        "receita_liquida": str(resultado.receita_liquida),
        "lucro_bruto": str(resultado.lucro_bruto),
        "resultado_operacional": str(resultado.resultado_operacional),
        "resultado_liquido": str(resultado.resultado_liquido),
        "valor_sem_classificacao": str(resultado.valor_sem_classificacao),
    }


@router.get("/planos-contabeis-receita")
async def listar_contas_contabeis_de_receita(session: SessionDep, usuario: LeadsManageDep) -> dict:
    """Opções mínimas para classificar as receitas futuras da proposta, sem
    exigir permissão de leitura do restante do módulo financeiro."""
    contas = (
        await session.execute(
            select(PlanoContas.id, PlanoContas.codigo, PlanoContas.nome)
            .where(
                PlanoContas.organizacao_id == usuario.organizacao_id,
                PlanoContas.natureza == "receita",
                PlanoContas.ativo.is_(True),
            )
            .order_by(PlanoContas.codigo)
        )
    ).all()
    return {"itens": [{"id": item.id, "codigo": item.codigo, "nome": item.nome} for item in contas]}


@router.get("/dre/caixa")
async def obter_resumo_caixa_dre(
    session: SessionDep,
    usuario: ViewDep,
    data_de: Annotated[date, Query()],
    data_ate: Annotated[date, Query()],
) -> dict:
    """Separação gerencial entre caixa efetivamente baixado e vencimentos.

    Não é DRE fiscal: realizado usa a data de baixa; previsão usa vencimentos
    ainda em aberto no intervalo. O escopo é sempre a organização autenticada.
    """
    if data_ate < data_de:
        raise HTTPException(422, "data_ate não pode ser anterior a data_de")

    linhas = (
        await session.execute(
            select(
                LancamentoFinanceiro.tipo,
                func.coalesce(
                    func.sum(
                        case(
                            (
                                (ParcelaFinanceira.pago_em >= data_de) & (ParcelaFinanceira.pago_em <= data_ate),
                                ParcelaFinanceira.valor_pago,
                            ),
                            else_=0,
                        )
                    ),
                    0,
                ),
                func.coalesce(
                    func.sum(
                        case(
                            (
                                (ParcelaFinanceira.vencimento >= data_de)
                                & (ParcelaFinanceira.vencimento <= data_ate)
                                & (ParcelaFinanceira.status != "cancelada"),
                                func.greatest(
                                    ParcelaFinanceira.valor - func.coalesce(ParcelaFinanceira.valor_pago, 0), 0
                                ),
                            ),
                            else_=0,
                        )
                    ),
                    0,
                ),
            )
            .join(LancamentoFinanceiro, LancamentoFinanceiro.id == ParcelaFinanceira.lancamento_id)
            .where(
                ParcelaFinanceira.organizacao_id == usuario.organizacao_id,
                LancamentoFinanceiro.organizacao_id == usuario.organizacao_id,
                LancamentoFinanceiro.status != "cancelado",
            )
            .group_by(LancamentoFinanceiro.tipo)
        )
    ).all()
    totais = {
        tipo: {"realizado": Decimal(realizado), "em_aberto": Decimal(em_aberto)}
        for tipo, realizado, em_aberto in linhas
    }
    receber = totais.get("receber", {"realizado": Decimal(0), "em_aberto": Decimal(0)})
    pagar = totais.get("pagar", {"realizado": Decimal(0), "em_aberto": Decimal(0)})
    return {
        "data_de": data_de,
        "data_ate": data_ate,
        "criterio": {
            "realizado": "Baixas registradas por data de pagamento no período",
            "em_aberto": "Saldo de parcelas não canceladas com vencimento no período; não representa previsão de recebimento garantido",
        },
        "recebido": str(receber["realizado"]),
        "pago": str(pagar["realizado"]),
        "saldo_caixa": str(receber["realizado"] - pagar["realizado"]),
        "a_receber_vencimentos": str(receber["em_aberto"]),
        "a_pagar_vencimentos": str(pagar["em_aberto"]),
        "saldo_previsto_vencimentos": str(receber["em_aberto"] - pagar["em_aberto"]),
    }
