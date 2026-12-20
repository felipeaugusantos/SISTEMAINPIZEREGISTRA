import calendar
from datetime import UTC, date, datetime
from decimal import ROUND_DOWN, Decimal
from typing import Annotated

from fastapi import Depends, HTTPException, Request
from sqlalchemy import exists, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import UsuarioAutenticado, exigir_permissao, hash_ip
from app.crm import registrar_evento_operacional
from app.database import get_session
from app.datas import hoje_brasil
from app.models import (
    CategoriaFinanceira,
    EmpresaCRM,
    EventoAuditoria,
    FormaPagamentoFinanceira,
    HistoricoFinanceiro,
    LancamentoFinanceiro,
    Lead,
    PlanoContas,
    ProcessoMonitorado,
    StatusLead,
)
from app.proxy import cliente_ip

PREFIXO_FINANCEIRO = "/v1/admin/financeiro"
SessionDep = Annotated[AsyncSession, Depends(get_session)]


ViewDep = Annotated[UsuarioAutenticado, Depends(exigir_permissao("finance.view"))]


ManageDep = Annotated[UsuarioAutenticado, Depends(exigir_permissao("finance.manage"))]


ApproveDep = Annotated[UsuarioAutenticado, Depends(exigir_permissao("finance.approve"))]


ExportDep = Annotated[UsuarioAutenticado, Depends(exigir_permissao("finance.export"))]


LeadsManageDep = Annotated[UsuarioAutenticado, Depends(exigir_permissao("leads.manage"))]


STATUS_CLIENTE = frozenset({StatusLead.PROPOSTA_ENVIADA, StatusLead.CONVERTIDO})


PERFIS_LOG_FINANCEIRO = frozenset({"administrador", "tech", "ceo", "financeiro"})


async def exigir_acesso_log_financeiro(usuario: ViewDep) -> UsuarioAutenticado:
    if usuario.perfil not in PERFIS_LOG_FINANCEIRO:
        raise HTTPException(403, "Log financeiro disponível somente para Administrador, Tech, CEO e Financeiro")
    return usuario


LogDep = Annotated[UsuarioAutenticado, Depends(exigir_acesso_log_financeiro)]


def _auditar(
    session: AsyncSession,
    request: Request,
    usuario: UsuarioAutenticado,
    acao: str,
    recurso: str,
    detalhes: dict,
) -> None:
    session.add(
        EventoAuditoria(
            organizacao_id=usuario.organizacao_id,
            actor_id=usuario.id,
            ator=usuario.ator,
            acao=acao[:20],
            recurso=recurso[:180],
            sucesso=True,
            status_http=200,
            ip_hash=hash_ip(cliente_ip(request)),
            detalhes=detalhes,
        )
    )


def _registrar_historico(
    session: AsyncSession,
    usuario: UsuarioAutenticado,
    lancamento_id: int,
    acao: str,
    descricao: str,
    detalhes: dict,
    parcela_id: int | None = None,
) -> None:
    session.add(
        HistoricoFinanceiro(
            organizacao_id=usuario.organizacao_id,
            lancamento_id=lancamento_id,
            parcela_id=parcela_id,
            acao=acao,
            ator=usuario.ator,
            descricao=descricao[:500],
            detalhes=detalhes,
        )
    )
    registrar_evento_operacional(
        session,
        organizacao_id=usuario.organizacao_id,
        dominio="financeiro",
        tipo=f"financeiro.{acao}",
        entidade_tipo="parcela" if parcela_id else "lancamento",
        entidade_id=parcela_id or lancamento_id,
        ator=usuario.ator,
        ator_id=usuario.id,
        payload={"lancamento_id": lancamento_id, **detalhes},
    )


async def _forma_pagamento(
    session: AsyncSession,
    usuario: UsuarioAutenticado,
    forma_id: int | None,
    *,
    exigir_ativa: bool = True,
) -> FormaPagamentoFinanceira | None:
    if not forma_id:
        return None
    filtros = [
        FormaPagamentoFinanceira.id == forma_id,
        FormaPagamentoFinanceira.organizacao_id == usuario.organizacao_id,
    ]
    if exigir_ativa:
        filtros.append(FormaPagamentoFinanceira.ativo.is_(True))
    forma = (await session.execute(select(FormaPagamentoFinanceira).where(*filtros))).scalar_one_or_none()
    if not forma:
        raise HTTPException(404, "Forma de pagamento não encontrada ou inativa")
    return forma


def _validar_parcelamento(forma: FormaPagamentoFinanceira | None, quantidade: int) -> None:
    if not forma:
        return
    limite = forma.maximo_parcelas if forma.permite_parcelamento else 1
    if quantidade > limite:
        raise HTTPException(422, f"{forma.nome} permite no máximo {limite} parcela(s)")


def _mes_seguinte(valor: date, meses: int) -> date:
    indice = valor.month - 1 + meses
    ano, mes = valor.year + indice // 12, indice % 12 + 1
    return date(ano, mes, min(valor.day, calendar.monthrange(ano, mes)[1]))


def _parcelar(total: Decimal, quantidade: int) -> list[Decimal]:
    centavos = Decimal("0.01")
    base = (total / quantidade).quantize(centavos, rounding=ROUND_DOWN)
    valores = [base] * quantidade
    valores[-1] += total - sum(valores)
    return valores


def _empresa_cliente(usuario: UsuarioAutenticado):
    lead_elegivel = exists(
        select(Lead.id).where(
            Lead.empresa_id == EmpresaCRM.id,
            Lead.organizacao_id == usuario.organizacao_id,
            Lead.status.in_(STATUS_CLIENTE),
        )
    )
    processo_monitorado = exists(
        select(ProcessoMonitorado.id).where(
            ProcessoMonitorado.empresa_id == EmpresaCRM.id,
            ProcessoMonitorado.organizacao_id == usuario.organizacao_id,
        )
    )
    return or_(lead_elegivel, processo_monitorado)


async def _validar_referencias(
    session: AsyncSession,
    usuario: UsuarioAutenticado,
    tipo: str,
    empresa_id: int | None,
    categoria_id: int | None,
    conta_contabil_id: int | None = None,
) -> None:
    if empresa_id:
        filtros_empresa = [
            EmpresaCRM.id == empresa_id,
            EmpresaCRM.organizacao_id == usuario.organizacao_id,
        ]
        if tipo == "receber":
            filtros_empresa.append(_empresa_cliente(usuario))
        cliente_elegivel = (await session.execute(select(EmpresaCRM.id).where(*filtros_empresa))).scalar_one_or_none()
        if not cliente_elegivel:
            detalhe = (
                "Empresa ainda não é cliente: requer proposta enviada, conversão ou processo monitorado"
                if tipo == "receber"
                else "Empresa ou fornecedor não encontrado"
            )
            raise HTTPException(422, detalhe)
    if categoria_id:
        categoria = (
            await session.execute(
                select(CategoriaFinanceira).where(
                    CategoriaFinanceira.id == categoria_id,
                    CategoriaFinanceira.organizacao_id == usuario.organizacao_id,
                )
            )
        ).scalar_one_or_none()
        if not categoria:
            raise HTTPException(404, "Categoria não encontrada")
        if categoria.tipo not in {"ambos", tipo}:
            raise HTTPException(422, "Categoria incompatível com o tipo do lançamento")
    if conta_contabil_id is None:
        raise HTTPException(422, "Informe o plano contábil do lançamento")
    natureza_contabil = "receita" if tipo == "receber" else "despesa"
    conta = (
        await session.execute(
            select(PlanoContas.id).where(
                PlanoContas.id == conta_contabil_id,
                PlanoContas.organizacao_id == usuario.organizacao_id,
                PlanoContas.natureza == natureza_contabil,
                PlanoContas.ativo.is_(True),
            )
        )
    ).scalar_one_or_none()
    if not conta:
        raise HTTPException(422, "Conta contábil inexistente, inativa ou incompatível com o tipo do lançamento")


async def _atualizar_status(lancamento: LancamentoFinanceiro) -> None:
    if lancamento.status == "cancelado":
        return
    abertas = [p for p in lancamento.parcelas if p.status != "paga"]
    pagas = len(lancamento.parcelas) - len(abertas)
    lancamento.status = "pago" if not abertas else ("parcial" if pagas else "aberto")
    lancamento.atualizado_em = datetime.now(UTC)


def _serializar(lancamento: LancamentoFinanceiro) -> dict:
    hoje = hoje_brasil()
    parcelas = [
        {
            "id": p.id,
            "numero": p.numero,
            "vencimento": p.vencimento,
            "valor": float(p.valor),
            "valor_pago": float(p.valor_pago or 0),
            "status": "atrasada" if p.status == "aberta" and p.vencimento < hoje else p.status,
            "pago_em": p.pago_em,
            "forma_pagamento": p.forma_pagamento,
        }
        for p in lancamento.parcelas
    ]
    return {
        "id": lancamento.id,
        "lead_id": lancamento.lead_id,
        "proposta_id": lancamento.proposta_id,
        "tipo": lancamento.tipo,
        "descricao": lancamento.descricao,
        "documento": lancamento.documento,
        "competencia": lancamento.competencia,
        "valor_total": float(lancamento.valor_total),
        "status": lancamento.status,
        "empresa_id": lancamento.empresa_id,
        "empresa": lancamento.empresa_registro.nome if lancamento.empresa_registro else None,
        "categoria_id": lancamento.categoria_id,
        "categoria": lancamento.categoria.nome if lancamento.categoria else None,
        "conta_contabil_id": lancamento.conta_contabil_id,
        "conta_contabil": lancamento.conta_contabil.nome if lancamento.conta_contabil else None,
        "forma_pagamento_id": lancamento.forma_pagamento_id,
        "forma_pagamento": lancamento.forma_pagamento.nome if lancamento.forma_pagamento else None,
        "observacoes": lancamento.observacoes,
        "criado_em": lancamento.criado_em,
        "parcelas": parcelas,
    }
