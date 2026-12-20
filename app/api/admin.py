from datetime import UTC, datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import UsuarioAutenticado, exigir_permissao
from app.database import get_session
from app.models import (
    AfinidadeClasse,
    AvaliacaoRiscoMarca,
    Lead,
    MarcaAltoRenome,
    Movimentacao,
    PesquisaMarca,
    StatusLead,
)
from app.schemas import AdminResumoResponse

router = APIRouter(prefix="/v1/admin", tags=["painel administrativo"])
SessionDep = Annotated[AsyncSession, Depends(get_session)]
AdminDep = Annotated[UsuarioAutenticado, Depends(exigir_permissao("dashboard.view"))]

JANELA_TENDENCIA_DIAS = 30


@router.get("/resumo", response_model=AdminResumoResponse)
async def obter_resumo(session: SessionDep, usuario: AdminDep) -> AdminResumoResponse:
    organizacao_id = getattr(usuario, "organizacao_id", 1)
    agora = datetime.now(UTC)
    inicio_atual = agora - timedelta(days=JANELA_TENDENCIA_DIAS)
    inicio_anterior = agora - timedelta(days=2 * JANELA_TENDENCIA_DIAS)

    def janela(coluna, *filtros):
        """Conta registros nos 30 dias recentes e nos 30 anteriores."""
        return tuple(
            select(func.count())
            .select_from(coluna.class_)
            .where(*filtros, coluna >= inicio, coluna < fim)
            .scalar_subquery()
            for inicio, fim in ((inicio_atual, agora), (inicio_anterior, inicio_atual))
        )

    def janela_risco(*filtros):
        # Usa a criação da pesquisa: AvaliacaoRiscoMarca.calculado_em tem onupdate e
        # mudaria a cada revisão humana, inflando a tendência sem novo cálculo.
        return tuple(
            select(func.count())
            .select_from(AvaliacaoRiscoMarca)
            .join(PesquisaMarca, PesquisaMarca.id == AvaliacaoRiscoMarca.pesquisa_id)
            .where(
                PesquisaMarca.organizacao_id == organizacao_id,
                PesquisaMarca.criado_em >= inicio,
                PesquisaMarca.criado_em < fim,
                *filtros,
            )
            .scalar_subquery()
            for inicio, fim in ((inicio_atual, agora), (inicio_anterior, inicio_atual))
        )

    metricas = (
        await session.execute(
            select(
                select(func.count()).select_from(Lead).where(Lead.organizacao_id == organizacao_id).scalar_subquery(),
                (
                    select(func.count())
                    .select_from(Lead)
                    .where(Lead.status == StatusLead.NOVO, Lead.organizacao_id == organizacao_id)
                    .scalar_subquery()
                ),
                select(func.count())
                .select_from(PesquisaMarca)
                .where(PesquisaMarca.organizacao_id == organizacao_id)
                .scalar_subquery(),
                select(func.max(Movimentacao.numero_rpi)).scalar_subquery(),
                (
                    select(func.count())
                    .select_from(MarcaAltoRenome)
                    .where(MarcaAltoRenome.vigente.is_(True))
                    .scalar_subquery()
                ),
                (
                    select(func.count())
                    .select_from(AfinidadeClasse)
                    .where(AfinidadeClasse.status_revisao == "pendente")
                    .scalar_subquery()
                ),
                select(func.count())
                .select_from(AvaliacaoRiscoMarca)
                .join(PesquisaMarca, PesquisaMarca.id == AvaliacaoRiscoMarca.pesquisa_id)
                .where(PesquisaMarca.organizacao_id == organizacao_id)
                .scalar_subquery(),
                (
                    select(func.count())
                    .select_from(AvaliacaoRiscoMarca)
                    .join(PesquisaMarca, PesquisaMarca.id == AvaliacaoRiscoMarca.pesquisa_id)
                    .where(
                        AvaliacaoRiscoMarca.nivel.in_(["alto", "critico"]),
                        PesquisaMarca.organizacao_id == organizacao_id,
                    )
                    .scalar_subquery()
                ),
                (
                    select(func.count())
                    .select_from(AvaliacaoRiscoMarca)
                    .join(PesquisaMarca, PesquisaMarca.id == AvaliacaoRiscoMarca.pesquisa_id)
                    .where(
                        AvaliacaoRiscoMarca.nivel_humano.is_(None),
                        PesquisaMarca.organizacao_id == organizacao_id,
                    )
                    .scalar_subquery()
                ),
                *janela(PesquisaMarca.criado_em, PesquisaMarca.organizacao_id == organizacao_id),
                *janela(Lead.criado_em, Lead.organizacao_id == organizacao_id),
                *janela_risco(),
                *janela_risco(AvaliacaoRiscoMarca.nivel.in_(["alto", "critico"])),
            )
        )
    ).one()
    return AdminResumoResponse(
        leads_total=metricas[0],
        leads_novos=metricas[1],
        pesquisas_total=metricas[2],
        ultima_rpi=metricas[3],
        alto_renome_vigentes=metricas[4],
        afinidades_pendentes=metricas[5],
        riscos_calculados=metricas[6],
        riscos_elevados=metricas[7],
        riscos_pendentes_revisao=metricas[8],
        pesquisas_30d=metricas[9],
        pesquisas_30d_anteriores=metricas[10],
        leads_30d=metricas[11],
        leads_30d_anteriores=metricas[12],
        riscos_30d=metricas[13],
        riscos_30d_anteriores=metricas[14],
        riscos_elevados_30d=metricas[15],
        riscos_elevados_30d_anteriores=metricas[16],
    )
