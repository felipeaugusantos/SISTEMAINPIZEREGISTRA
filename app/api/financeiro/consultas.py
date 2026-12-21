import csv
import io
from datetime import date
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import StreamingResponse
from sqlalchemy import func, or_, select
from sqlalchemy.orm import selectinload

from app.api.financeiro.comum import (
    PREFIXO_FINANCEIRO,
    ExportDep,
    LogDep,
    SessionDep,
    ViewDep,
)
from app.models import (
    HistoricoFinanceiro,
    LancamentoFinanceiro,
)

router = APIRouter(prefix=PREFIXO_FINANCEIRO, tags=["financeiro"])


@router.get("/lancamentos/{lancamento_id}/historico")
async def historico_lancamento(lancamento_id: int, session: SessionDep, usuario: ViewDep) -> dict:
    existe = (
        await session.execute(
            select(LancamentoFinanceiro.id).where(
                LancamentoFinanceiro.id == lancamento_id,
                LancamentoFinanceiro.organizacao_id == usuario.organizacao_id,
            )
        )
    ).scalar_one_or_none()
    if not existe:
        raise HTTPException(404, "Lançamento não encontrado")
    eventos = (
        (
            await session.execute(
                select(HistoricoFinanceiro)
                .where(
                    HistoricoFinanceiro.lancamento_id == lancamento_id,
                    HistoricoFinanceiro.organizacao_id == usuario.organizacao_id,
                )
                .order_by(HistoricoFinanceiro.criado_em.desc(), HistoricoFinanceiro.id.desc())
            )
        )
        .scalars()
        .all()
    )
    return {
        "itens": [
            {
                "id": x.id,
                "acao": x.acao,
                "descricao": x.descricao,
                "ator": x.ator,
                "parcela_id": x.parcela_id,
                "detalhes": x.detalhes,
                "criado_em": x.criado_em,
            }
            for x in eventos
        ]
    }


@router.get("/logs")
async def listar_logs_financeiros(
    session: SessionDep,
    usuario: LogDep,
    acao: Literal["baixa", "estorno", "cancelamento"] | None = None,
    inicio: date | None = None,
    fim: date | None = None,
    busca: Annotated[str | None, Query(max_length=120)] = None,
    limite: Annotated[int, Query(ge=1, le=500)] = 200,
) -> dict:
    filtros = [HistoricoFinanceiro.organizacao_id == usuario.organizacao_id]
    if acao:
        filtros.append(HistoricoFinanceiro.acao == acao)
    if inicio:
        filtros.append(func.date(HistoricoFinanceiro.criado_em) >= inicio)
    if fim:
        filtros.append(func.date(HistoricoFinanceiro.criado_em) <= fim)
    if busca:
        termo = f"%{busca.strip()}%"
        filtros.append(
            or_(
                LancamentoFinanceiro.descricao.ilike(termo),
                LancamentoFinanceiro.documento.ilike(termo),
                HistoricoFinanceiro.ator.ilike(termo),
                HistoricoFinanceiro.descricao.ilike(termo),
            )
        )
    linhas = (
        await session.execute(
            select(HistoricoFinanceiro, LancamentoFinanceiro)
            .join(
                LancamentoFinanceiro,
                LancamentoFinanceiro.id == HistoricoFinanceiro.lancamento_id,
            )
            .where(*filtros)
            .order_by(HistoricoFinanceiro.criado_em.desc(), HistoricoFinanceiro.id.desc())
            .limit(limite)
        )
    ).all()
    return {
        "itens": [
            {
                "id": evento.id,
                "acao": evento.acao,
                "descricao": evento.descricao,
                "ator": evento.ator,
                "detalhes": evento.detalhes,
                "criado_em": evento.criado_em,
                "lancamento_id": lancamento.id,
                "lancamento": lancamento.descricao,
                "documento": lancamento.documento,
                "tipo": lancamento.tipo,
                "parcela_id": evento.parcela_id,
            }
            for evento, lancamento in linhas
        ],
        "total": len(linhas),
        "limite": limite,
    }


@router.get("/exportar.csv")
async def exportar(
    session: SessionDep,
    usuario: ExportDep,
    tipo: Literal["pagar", "receber"] | None = None,
) -> StreamingResponse:
    filtros = [LancamentoFinanceiro.organizacao_id == usuario.organizacao_id]
    if tipo:
        filtros.append(LancamentoFinanceiro.tipo == tipo)
    itens = (
        (
            await session.execute(
                select(LancamentoFinanceiro)
                .options(
                    selectinload(LancamentoFinanceiro.parcelas),
                    selectinload(LancamentoFinanceiro.empresa_registro),
                    selectinload(LancamentoFinanceiro.categoria),
                )
                .where(*filtros)
                .order_by(LancamentoFinanceiro.id)
            )
        )
        .scalars()
        .all()
    )
    arquivo = io.StringIO()
    writer = csv.writer(arquivo, delimiter=";")
    writer.writerow(
        [
            "ID",
            "Tipo",
            "Descrição",
            "Empresa",
            "Categoria",
            "Status",
            "Valor total",
            "Parcela",
            "Vencimento",
            "Valor parcela",
            "Valor pago",
            "Data baixa",
        ]
    )
    for item in itens:
        for p in item.parcelas:
            writer.writerow(
                [
                    item.id,
                    item.tipo,
                    item.descricao,
                    item.empresa_registro.nome if item.empresa_registro else "",
                    item.categoria.nome if item.categoria else "",
                    item.status,
                    item.valor_total,
                    p.numero,
                    p.vencimento,
                    p.valor,
                    p.valor_pago,
                    p.pago_em or "",
                ]
            )
    return StreamingResponse(
        iter(("\ufeff" + arquivo.getvalue(),)),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="financeiro.csv"'},
    )
