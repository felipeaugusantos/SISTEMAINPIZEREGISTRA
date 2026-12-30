from datetime import UTC, datetime
from decimal import Decimal

from fastapi import APIRouter, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.api.financeiro.comum import (
    PREFIXO_FINANCEIRO,
    ApproveDep,
    ManageDep,
    SessionDep,
    _atualizar_status,
    _auditar,
    _forma_pagamento,
    _registrar_historico,
)
from app.api.financeiro.contas import conta_ativa
from app.api.financeiro.schemas import BaixaCreate, Justificativa
from app.api.leads_propostas import sincronizar_pagamento_proposta_por_id
from app.auth import UsuarioAutenticado, hash_ip
from app.models import (
    ComissaoFinanceira,
    EventoAuditoria,
    LancamentoFinanceiro,
    Lead,
    ParcelaFinanceira,
    UsuarioOperacoes,
)
from app.proxy import cliente_ip

router = APIRouter(prefix=PREFIXO_FINANCEIRO, tags=["financeiro"])


async def _parcela(session: AsyncSession, usuario: UsuarioAutenticado, parcela_id: int) -> ParcelaFinanceira:
    parcela = (
        await session.execute(
            select(ParcelaFinanceira)
            .join(
                LancamentoFinanceiro,
                LancamentoFinanceiro.id == ParcelaFinanceira.lancamento_id,
            )
            .options(selectinload(ParcelaFinanceira.lancamento).selectinload(LancamentoFinanceiro.parcelas))
            .where(
                ParcelaFinanceira.id == parcela_id,
                ParcelaFinanceira.organizacao_id == usuario.organizacao_id,
                LancamentoFinanceiro.organizacao_id == usuario.organizacao_id,
            )
            .with_for_update(of=(LancamentoFinanceiro, ParcelaFinanceira))
        )
    ).scalar_one_or_none()
    if not parcela:
        raise HTTPException(404, "Parcela não encontrada")
    return parcela


async def _gerar_comissao_se_aplicavel(session: AsyncSession, parcela: ParcelaFinanceira) -> dict | None:
    """Achado FASE7-7 da auditoria (04/09/2026): gera a comissão do
    responsável pelo lead quando uma parcela de receita é baixada -- silencioso
    (não gera nada) se o lançamento não for "receber", não tiver lead
    vinculado, o lead não tiver responsável, ou o responsável não tiver
    percentual_comissao configurado (retrocompatível: sem opt-in, nada muda).

    Há UNIQUE(parcela_id) e o estorno só marca a comissão como "cancelada" (não
    apaga). Baixar de novo uma parcela estornada reativa essa mesma linha em vez
    de inserir outra; nesse caso devolve o estado anterior da comissão para o
    chamador registrar na auditoria (pago_em/pago_por são zerados na linha, então
    sem esse registro a informação de um pagamento anterior se perderia)."""
    lancamento = parcela.lancamento
    if lancamento.tipo != "receber" or not lancamento.lead_id:
        return None
    lead = await session.get(Lead, lancamento.lead_id)
    if lead is None or not lead.responsavel_id:
        return None
    operador = await session.get(UsuarioOperacoes, lead.responsavel_id)
    if operador is None or not operador.percentual_comissao:
        return None
    valor_comissao = (parcela.valor_pago * operador.percentual_comissao / Decimal(100)).quantize(Decimal("0.01"))
    existente = (
        await session.execute(
            select(ComissaoFinanceira).where(
                ComissaoFinanceira.parcela_id == parcela.id,
                ComissaoFinanceira.organizacao_id == lancamento.organizacao_id,
            )
        )
    ).scalar_one_or_none()
    if existente is not None:
        if existente.status != "cancelada":
            return None
        anterior = {
            "comissao_id": existente.id,
            "usuario_id": existente.usuario_id,
            "valor_base": str(existente.valor_base),
            "percentual": str(existente.percentual),
            "valor_comissao": str(existente.valor_comissao),
            "pago_em": str(existente.pago_em) if existente.pago_em else None,
            "pago_por": existente.pago_por,
        }
        existente.usuario_id = operador.id
        existente.valor_base = parcela.valor_pago
        existente.percentual = operador.percentual_comissao
        existente.valor_comissao = valor_comissao
        existente.status = "pendente"
        existente.pago_em = None
        existente.pago_por = None
        return anterior
    session.add(
        ComissaoFinanceira(
            organizacao_id=lancamento.organizacao_id,
            usuario_id=operador.id,
            lancamento_id=lancamento.id,
            parcela_id=parcela.id,
            valor_base=parcela.valor_pago,
            percentual=operador.percentual_comissao,
            valor_comissao=valor_comissao,
        )
    )
    return None


def _registrar_reativacao_comissao(
    session: AsyncSession,
    parcela: ParcelaFinanceira,
    anterior: dict | None,
    *,
    ator: str,
    actor_id: int | None = None,
    ip_hash: str | None = None,
) -> None:
    """Grava o estado anterior de uma comissão reativada por
    _gerar_comissao_se_aplicavel. Compartilhado entre a baixa manual e o
    webhook do gateway: sem isso, o pagamento anterior (pago_em/pago_por,
    zerados na reativação) se perderia no caminho que esquecesse de chamar."""
    if anterior is None:
        return
    session.add(
        EventoAuditoria(
            organizacao_id=parcela.organizacao_id,
            actor_id=actor_id,
            ator=ator,
            acao="reativar_comissao",
            recurso=f"comissao-financeira:{anterior['comissao_id']}"[:180],
            sucesso=True,
            status_http=200,
            ip_hash=ip_hash,
            detalhes={"parcela_id": parcela.id, "estado_anterior": anterior},
        )
    )


async def _cancelar_comissao_da_parcela(session: AsyncSession, parcela_id: int) -> None:
    """Achado FASE7-7/4 da auditoria: estornar a baixa que gerou uma comissão
    cancela a comissão (nunca deleta -- mantém rastro de que existiu e foi
    cancelada). Se a comissão já tinha sido paga, o cancelamento fica
    registrado mesmo assim -- reconciliar o valor já pago é decisão humana,
    não automática."""
    comissao = (
        await session.execute(
            select(ComissaoFinanceira).where(
                ComissaoFinanceira.parcela_id == parcela_id, ComissaoFinanceira.status != "cancelada"
            )
        )
    ).scalar_one_or_none()
    if comissao is not None:
        comissao.status = "cancelada"


@router.post("/parcelas/{parcela_id}/baixar")
async def baixar(
    parcela_id: int, dados: BaixaCreate, request: Request, session: SessionDep, usuario: ManageDep
) -> dict:
    parcela = await _parcela(session, usuario, parcela_id)
    if parcela.lancamento.status == "cancelado" or parcela.status == "paga":
        raise HTTPException(409, "Parcela não pode ser baixada")
    if dados.valor_pago != Decimal(parcela.valor):
        raise HTTPException(422, "Neste MVP, a baixa deve usar o valor integral da parcela")
    forma = await _forma_pagamento(session, usuario, dados.forma_pagamento_id)
    conta = None
    if dados.conta_id is not None:
        conta = await conta_ativa(session, usuario.organizacao_id, dados.conta_id)
        if dados.pago_em < conta.data_saldo_inicial:
            raise HTTPException(
                422,
                f"A data da baixa é anterior ao saldo inicial da conta {conta.nome} "
                f"({conta.data_saldo_inicial:%d/%m/%Y}) e não entraria no saldo",
            )
    parcela.conta_id = conta.id if conta else None
    parcela.valor_pago, parcela.pago_em, parcela.forma_pagamento = (
        dados.valor_pago,
        dados.pago_em,
        forma.nome,
    )
    parcela.forma_pagamento_id = forma.id
    parcela.observacoes_baixa, parcela.status = (dados.observacoes or "").strip() or None, "paga"
    await _atualizar_status(parcela.lancamento)
    comissao_anterior = await _gerar_comissao_se_aplicavel(session, parcela)
    _registrar_reativacao_comissao(
        session,
        parcela,
        comissao_anterior,
        ator=usuario.ator,
        actor_id=usuario.id,
        ip_hash=hash_ip(cliente_ip(request)),
    )
    if parcela.lancamento.proposta_id:
        await sincronizar_pagamento_proposta_por_id(session, usuario.organizacao_id, parcela.lancamento.proposta_id)
    _auditar(
        session,
        request,
        usuario,
        "baixar_parcela",
        f"parcela-financeira:{parcela.id}",
        {"valor": str(dados.valor_pago), "data": str(dados.pago_em), "conta_id": conta.id if conta else None},
    )
    _registrar_historico(
        session,
        usuario,
        parcela.lancamento_id,
        "baixa",
        f"Baixa da {parcela.numero}ª parcela registrada",
        {
            "valor": str(dados.valor_pago),
            "data": str(dados.pago_em),
            "forma_pagamento": forma.nome,
            "conta": conta.nome if conta else None,
            "observacoes": dados.observacoes,
        },
        parcela.id,
    )
    await session.commit()
    return {"status": "paga"}


@router.post("/parcelas/{parcela_id}/estornar")
async def estornar(
    parcela_id: int,
    dados: Justificativa,
    request: Request,
    session: SessionDep,
    usuario: ApproveDep,
) -> dict:
    parcela = await _parcela(session, usuario, parcela_id)
    if parcela.status != "paga":
        raise HTTPException(409, "Somente parcelas pagas podem ser estornadas")
    anterior = str(parcela.valor_pago)
    forma_anterior = parcela.forma_pagamento
    conta_anterior = parcela.conta_id
    parcela.valor_pago, parcela.pago_em, parcela.forma_pagamento = Decimal(0), None, None
    parcela.forma_pagamento_id = None
    parcela.conta_id = None
    parcela.observacoes_baixa, parcela.status = None, "aberta"
    await _atualizar_status(parcela.lancamento)
    await _cancelar_comissao_da_parcela(session, parcela.id)
    if parcela.lancamento.proposta_id:
        await sincronizar_pagamento_proposta_por_id(session, usuario.organizacao_id, parcela.lancamento.proposta_id)
    _auditar(
        session,
        request,
        usuario,
        "estornar_baixa",
        f"parcela-financeira:{parcela.id}",
        {"valor_anterior": anterior, "motivo": dados.motivo, "conta_id": conta_anterior},
    )
    _registrar_historico(
        session,
        usuario,
        parcela.lancamento_id,
        "estorno",
        f"Baixa da {parcela.numero}ª parcela estornada",
        {
            "valor_anterior": anterior,
            "forma_pagamento": forma_anterior,
            "motivo": dados.motivo.strip(),
        },
        parcela.id,
    )
    await session.commit()
    return {"status": "aberta"}


@router.post("/lancamentos/{lancamento_id}/cancelar")
async def cancelar(
    lancamento_id: int,
    dados: Justificativa,
    request: Request,
    session: SessionDep,
    usuario: ApproveDep,
) -> dict:
    lancamento = (
        await session.execute(
            select(LancamentoFinanceiro)
            .options(selectinload(LancamentoFinanceiro.parcelas))
            .where(
                LancamentoFinanceiro.id == lancamento_id,
                LancamentoFinanceiro.organizacao_id == usuario.organizacao_id,
            )
            .with_for_update(of=LancamentoFinanceiro)
        )
    ).scalar_one_or_none()
    if not lancamento:
        raise HTTPException(404, "Lançamento não encontrado")
    if lancamento.status == "cancelado" or any(p.status == "paga" for p in lancamento.parcelas):
        raise HTTPException(409, "Estorne as baixas antes de cancelar")
    lancamento.status, lancamento.cancelado_em = "cancelado", datetime.now(UTC)
    lancamento.cancelado_por, lancamento.cancelamento_motivo = usuario.ator, dados.motivo.strip()
    if lancamento.proposta_id:
        await sincronizar_pagamento_proposta_por_id(session, usuario.organizacao_id, lancamento.proposta_id)
    _auditar(
        session,
        request,
        usuario,
        "cancelar_lancamento",
        f"lancamento-financeiro:{lancamento.id}",
        {"motivo": dados.motivo},
    )
    _registrar_historico(
        session,
        usuario,
        lancamento.id,
        "cancelamento",
        "Lançamento cancelado",
        {"motivo": dados.motivo.strip()},
    )
    await session.commit()
    return {"status": "cancelado"}
