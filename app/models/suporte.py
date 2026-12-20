from datetime import datetime

from sqlalchemy import BigInteger, Boolean, DateTime, ForeignKey, Index, Integer, String, Text, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class ChamadoSuporte(Base):
    """Chamado de suporte aberto pelo cliente (portal) ou pela equipe em nome dele."""

    __tablename__ = "chamados_suporte"
    __table_args__ = (
        UniqueConstraint("organizacao_id", "sequencia", name="uq_chamado_suporte_sequencia"),
        Index("ix_chamados_suporte_org_status", "organizacao_id", "status"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    organizacao_id: Mapped[int] = mapped_column(ForeignKey("organizacoes.id", ondelete="CASCADE"), index=True)
    sequencia: Mapped[int] = mapped_column(Integer)
    lead_id: Mapped[int] = mapped_column(ForeignKey("leads.id", ondelete="CASCADE"), index=True)
    cliente_id: Mapped[int | None] = mapped_column(
        ForeignKey("clientes_portal.id", ondelete="SET NULL"), nullable=True, index=True
    )
    processo_id: Mapped[int | None] = mapped_column(
        ForeignKey("processos.id", ondelete="SET NULL"), nullable=True, index=True
    )
    responsavel_id: Mapped[int | None] = mapped_column(
        ForeignKey("usuarios_operacoes.id", ondelete="SET NULL"), nullable=True, index=True
    )
    assunto: Mapped[str] = mapped_column(String(200))
    categoria: Mapped[str] = mapped_column(String(30), default="duvida", server_default="duvida")
    prioridade: Mapped[str] = mapped_column(String(10), default="normal", server_default="normal")
    status: Mapped[str] = mapped_column(String(20), default="aberto", server_default="aberto")
    origem: Mapped[str] = mapped_column(String(10), default="portal", server_default="portal")
    prazo_resposta_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    primeira_resposta_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    resolvido_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    criado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), index=True)
    atualizado_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class RespostaChamadoSuporte(Base):
    __tablename__ = "respostas_chamados_suporte"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    organizacao_id: Mapped[int] = mapped_column(ForeignKey("organizacoes.id", ondelete="CASCADE"), index=True)
    chamado_id: Mapped[int] = mapped_column(ForeignKey("chamados_suporte.id", ondelete="CASCADE"), index=True)
    autor_tipo: Mapped[str] = mapped_column(String(10))
    autor_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    mensagem: Mapped[str] = mapped_column(Text)
    # Nota interna: visível só para a equipe, nunca devolvida ao portal.
    interna: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    criado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
