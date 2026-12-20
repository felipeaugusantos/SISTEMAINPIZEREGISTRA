"""Fila "Meu dia": o que o atendimento precisa fazer agora, uma linha por oportunidade.

Junta o que antes ficava em lugares separados -- lembretes, próxima ação e
prazo (SLA) da etapa do quadro. Não grava nada: concluir lembrete continua
em app.api.crm_admin.
"""

from datetime import UTC, datetime, time, timedelta
from typing import Literal

from fastapi import APIRouter
from sqlalchemy import or_, select
from sqlalchemy.orm import selectinload

from app.api.juridico import FUSO_BRASIL
from app.api.leads import (
    KANBAN_ETAPAS,
    SLA_HORAS_POR_ETAPA,
    LeadsViewDep,
    SessionDep,
    _entradas_na_fase,
    _entrou_na_etapa_em,
    _kanban_etapa,
)
from app.models import Lead, LembreteCRM, StatusLead

router = APIRouter(tags=["meu-dia"])

GRUPOS = ("atrasados", "hoje", "parados")
LIMITE_POR_GRUPO = 100
_ENCERRADOS = (StatusLead.CONVERTIDO, StatusLead.DESCARTADO)


def _com_fuso(valor: datetime) -> datetime:
    return valor if valor.tzinfo else valor.replace(tzinfo=UTC)


def _classificar(lead: Lead, lembretes: list, sla_estourado: bool, agora: datetime, fim_do_dia: datetime):
    """Devolve (grupo, motivos, prazo mais antigo) ou None quando não há o que fazer hoje."""
    motivos: list[str] = []
    prazos: list[datetime] = []
    aberta = lead.status not in _ENCERRADOS
    for lembrete in lembretes:
        prazo = _com_fuso(lembrete.lembrar_em)
        motivos.append(f"{'Lembrete vencido' if prazo < agora else 'Lembrete de hoje'}: {lembrete.titulo}")
        prazos.append(prazo)
    if aberta and lead.proxima_acao_em is not None:
        prazo = _com_fuso(lead.proxima_acao_em)
        if prazo <= fim_do_dia:
            motivos.append("Próxima ação atrasada" if prazo < agora else "Próxima ação para hoje")
            prazos.append(prazo)
    if aberta and sla_estourado:
        motivos.append("Fora do prazo da etapa")
    if aberta and lead.proxima_acao_em is None:
        motivos.append("Sem próxima ação")
    if not motivos:
        return None
    if not prazos:
        return "parados", motivos, None
    mais_antigo = min(prazos)
    return ("atrasados" if mais_antigo < agora else "hoje"), motivos, mais_antigo


@router.get("/v1/admin/meu-dia")
async def meu_dia(
    session: SessionDep,
    usuario: LeadsViewDep,
    escopo: Literal["meus", "todos", "sem_responsavel"] = "meus",
) -> dict:
    agora = datetime.now(UTC)
    amanha = agora.astimezone(FUSO_BRASIL).date() + timedelta(days=1)
    fim_do_dia = datetime.combine(amanha, time.min, tzinfo=FUSO_BRASIL) - timedelta(microseconds=1)
    org = usuario.organizacao_id

    filtro_lembrete = [
        LembreteCRM.organizacao_id == org,
        LembreteCRM.status == "pendente",
        LembreteCRM.lembrar_em <= fim_do_dia,
    ]
    if escopo == "meus":
        # Lembrete sem responsável próprio é de quem atende o lead.
        filtro_lembrete.append(
            or_(
                LembreteCRM.responsavel_id == usuario.id,
                LembreteCRM.responsavel_id.is_(None) & (Lead.responsavel_id == usuario.id),
            )
        )
    elif escopo == "sem_responsavel":
        filtro_lembrete += [LembreteCRM.responsavel_id.is_(None), Lead.responsavel_id.is_(None)]
    lembretes = (
        (
            await session.execute(
                select(LembreteCRM)
                .join(Lead, (Lead.id == LembreteCRM.lead_id) & (Lead.organizacao_id == org))
                .where(*filtro_lembrete, Lead.arquivado_em.is_(None))
                .order_by(LembreteCRM.lembrar_em)
            )
        )
        .scalars()
        .all()
    )
    por_lead: dict[int, list[LembreteCRM]] = {}
    for lembrete in lembretes:
        por_lead.setdefault(lembrete.lead_id, []).append(lembrete)

    do_escopo = [Lead.status.not_in(_ENCERRADOS)]
    if escopo == "meus":
        do_escopo.append(Lead.responsavel_id == usuario.id)
    elif escopo == "sem_responsavel":
        do_escopo.append(Lead.responsavel_id.is_(None))
    # Além das abertas do escopo, entram os leads citados por um lembrete (inclusive já ganhos).
    condicao = do_escopo[0] if len(do_escopo) == 1 else do_escopo[0] & do_escopo[1]
    if por_lead:
        # Subconsulta, e não a lista de ids: ela cresce com a fila e estouraria o limite de parâmetros.
        condicao = or_(condicao, Lead.id.in_(select(LembreteCRM.lead_id).where(*filtro_lembrete)))
    leads = list(
        (
            await session.execute(
                select(Lead)
                .options(selectinload(Lead.responsavel))
                .where(Lead.organizacao_id == org, Lead.arquivado_em.is_(None), condicao)
            )
        )
        .scalars()
        .all()
    )
    entradas = await _entradas_na_fase(session, org, leads)

    grupos: dict[str, list[dict]] = {grupo: [] for grupo in GRUPOS}
    for lead in leads:
        etapa = _kanban_etapa(lead)
        sla_horas = SLA_HORAS_POR_ETAPA.get(etapa)
        entrou = _entrou_na_etapa_em(lead, entradas)
        estourado = (
            sla_horas is not None and entrou is not None and agora - _com_fuso(entrou) > timedelta(hours=sla_horas)
        )
        do_lead = por_lead.get(lead.id, [])
        resultado = _classificar(lead, do_lead, estourado, agora, fim_do_dia)
        if resultado is None:
            continue
        grupo, motivos, prazo = resultado
        grupos[grupo].append(
            {
                "lead_id": lead.id,
                "nome": lead.nome,
                "empresa": lead.empresa,
                "marca": lead.marca,
                "etapa": KANBAN_ETAPAS[etapa]["label"],
                "responsavel": getattr(lead.responsavel, "nome", None),
                "motivos": motivos,
                "prazo": prazo,
                "entrou_etapa_em": entrou,
                "lembretes": [item.id for item in do_lead],
            }
        )
    totais = {grupo: len(itens) for grupo, itens in grupos.items()}
    for itens in grupos.values():
        # Mais antigo primeiro: pelo prazo ou, sem prazo, por tempo parado na etapa.
        itens.sort(key=lambda item: _com_fuso(item["prazo"] or item["entrou_etapa_em"] or agora))
        del itens[LIMITE_POR_GRUPO:]
    return {
        "grupos": grupos,
        "totais": totais,
        "escopo": escopo,
        "acoes": {"concluir_lembretes": usuario.pode("crm.manage")},
        "atualizado_em": agora,
    }
