from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, Request
from sqlalchemy import select

from app.api.financeiro.comum import (
    PREFIXO_FINANCEIRO,
    ApproveDep,
    SessionDep,
    ViewDep,
    _auditar,
)
from app.datas import hoje_brasil
from app.models import (
    ComissaoFinanceira,
)

router = APIRouter(prefix=PREFIXO_FINANCEIRO, tags=["financeiro"])


@router.get("/comissoes")
async def listar_comissoes(
    session: SessionDep,
    usuario: ViewDep,
    usuario_id: Annotated[int | None, Query()] = None,
    status_comissao: Annotated[str | None, Query(alias="status")] = None,
) -> dict:
    filtros = [ComissaoFinanceira.organizacao_id == usuario.organizacao_id]
    if usuario_id:
        filtros.append(ComissaoFinanceira.usuario_id == usuario_id)
    if status_comissao:
        filtros.append(ComissaoFinanceira.status == status_comissao)
    itens = (
        (
            await session.execute(
                select(ComissaoFinanceira).where(*filtros).order_by(ComissaoFinanceira.criado_em.desc())
            )
        )
        .scalars()
        .all()
    )
    return {
        "itens": [
            {
                "id": c.id,
                "usuario_id": c.usuario_id,
                "usuario_nome": c.usuario.nome if c.usuario else None,
                "lancamento_id": c.lancamento_id,
                "parcela_id": c.parcela_id,
                "valor_base": str(c.valor_base),
                "percentual": str(c.percentual),
                "valor_comissao": str(c.valor_comissao),
                "status": c.status,
                "pago_em": c.pago_em,
            }
            for c in itens
        ]
    }


@router.post("/comissoes/{comissao_id}/pagar")
async def pagar_comissao(comissao_id: int, request: Request, session: SessionDep, usuario: ApproveDep) -> dict:
    comissao = (
        await session.execute(
            select(ComissaoFinanceira).where(
                ComissaoFinanceira.id == comissao_id, ComissaoFinanceira.organizacao_id == usuario.organizacao_id
            )
        )
    ).scalar_one_or_none()
    if comissao is None:
        raise HTTPException(404, "Comissão não encontrada")
    if comissao.status != "pendente":
        raise HTTPException(409, f'Comissão já está "{comissao.status}", não pode ser paga novamente')
    comissao.status = "paga"
    comissao.pago_em = hoje_brasil()
    comissao.pago_por = usuario.ator
    _auditar(
        session,
        request,
        usuario,
        "pagar_comissao",
        f"comissao-financeira:{comissao.id}",
        {"valor": str(comissao.valor_comissao), "usuario_id": comissao.usuario_id},
    )
    await session.commit()
    return {"status": "paga"}
