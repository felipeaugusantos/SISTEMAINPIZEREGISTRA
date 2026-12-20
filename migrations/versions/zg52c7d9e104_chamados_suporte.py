"""chamados de suporte (tickets) com respostas, SLA e RLS

Revision ID: zg52c7d9e104
Revises: zf51a8d3c207
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "zg52c7d9e104"
down_revision: str | None = "zf51a8d3c207"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TENANT = "NULLIF(current_setting('app.organizacao_id', true), '')::bigint"
SUPER = "current_setting('app.superadmin', true) = 'true'"
TABELAS = ("respostas_chamados_suporte", "chamados_suporte")


def upgrade() -> None:
    op.create_table(
        "chamados_suporte",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column("organizacao_id", sa.BigInteger(), sa.ForeignKey("organizacoes.id", ondelete="CASCADE"), nullable=False),
        sa.Column("sequencia", sa.Integer(), nullable=False),
        sa.Column("lead_id", sa.BigInteger(), sa.ForeignKey("leads.id", ondelete="CASCADE"), nullable=False),
        sa.Column("cliente_id", sa.BigInteger(), sa.ForeignKey("clientes_portal.id", ondelete="SET NULL")),
        sa.Column("processo_id", sa.BigInteger(), sa.ForeignKey("processos.id", ondelete="SET NULL")),
        sa.Column("responsavel_id", sa.BigInteger(), sa.ForeignKey("usuarios_operacoes.id", ondelete="SET NULL")),
        sa.Column("assunto", sa.String(200), nullable=False),
        sa.Column("categoria", sa.String(30), nullable=False, server_default="duvida"),
        sa.Column("prioridade", sa.String(10), nullable=False, server_default="normal"),
        sa.Column("status", sa.String(20), nullable=False, server_default="aberto"),
        sa.Column("origem", sa.String(10), nullable=False, server_default="portal"),
        sa.Column("prazo_resposta_em", sa.DateTime(timezone=True)),
        sa.Column("primeira_resposta_em", sa.DateTime(timezone=True)),
        sa.Column("resolvido_em", sa.DateTime(timezone=True)),
        sa.Column("criado_em", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("atualizado_em", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("organizacao_id", "sequencia", name="uq_chamado_suporte_sequencia"),
    )
    for coluna in ("organizacao_id", "lead_id", "cliente_id", "processo_id", "responsavel_id", "criado_em"):
        op.create_index(f"ix_chamados_suporte_{coluna}", "chamados_suporte", [coluna])
    op.create_index("ix_chamados_suporte_org_status", "chamados_suporte", ["organizacao_id", "status"])
    op.create_table(
        "respostas_chamados_suporte",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column("organizacao_id", sa.BigInteger(), sa.ForeignKey("organizacoes.id", ondelete="CASCADE"), nullable=False),
        sa.Column("chamado_id", sa.BigInteger(), sa.ForeignKey("chamados_suporte.id", ondelete="CASCADE"), nullable=False),
        sa.Column("autor_tipo", sa.String(10), nullable=False),
        sa.Column("autor_id", sa.BigInteger()),
        sa.Column("mensagem", sa.Text(), nullable=False),
        sa.Column("interna", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column("criado_em", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_respostas_chamados_suporte_organizacao_id", "respostas_chamados_suporte", ["organizacao_id"])
    op.create_index("ix_respostas_chamados_suporte_chamado_id", "respostas_chamados_suporte", ["chamado_id"])
    for tabela in TABELAS:
        op.execute(f'ALTER TABLE "{tabela}" ENABLE ROW LEVEL SECURITY')
        op.execute(f'ALTER TABLE "{tabela}" FORCE ROW LEVEL SECURITY')
        op.execute(
            f'CREATE POLICY tenant_isolation ON "{tabela}" '
            f"USING ({SUPER} OR organizacao_id = {TENANT}) "
            f"WITH CHECK ({SUPER} OR organizacao_id = {TENANT})"
        )


def downgrade() -> None:
    for tabela in TABELAS:
        op.execute(f'DROP POLICY IF EXISTS tenant_isolation ON "{tabela}"')
    op.drop_table("respostas_chamados_suporte")
    op.drop_table("chamados_suporte")
