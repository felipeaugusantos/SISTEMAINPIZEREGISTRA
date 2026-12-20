"""indices (organizacao_id, criado_em) para a tendencia da Visao geral

Revision ID: zh53d8e1f305
Revises: zg52c7d9e104
"""

from collections.abc import Sequence

from alembic import op

revision: str = "zh53d8e1f305"
down_revision: str | None = "zg52c7d9e104"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_index("ix_leads_organizacao_criado_em", "leads", ["organizacao_id", "criado_em"])
    op.create_index(
        "ix_pesquisas_marca_organizacao_criado_em", "pesquisas_marca", ["organizacao_id", "criado_em"]
    )


def downgrade() -> None:
    op.drop_index("ix_pesquisas_marca_organizacao_criado_em", table_name="pesquisas_marca")
    op.drop_index("ix_leads_organizacao_criado_em", table_name="leads")
