"""hash do arquivo nos extratos bancarios importados

Revision ID: zk86b2d4f1a7
Revises: zj75a1c3b8e2

A conciliacao passa a aceitar extrato em CSV, alem de OFX. Para avisar (e impedir) a
importacao do mesmo arquivo duas vezes, cada extrato guarda o SHA-256 do conteudo, unico por
organizacao. Extratos ja importados ficam com o hash nulo (varios nulos sao permitidos).
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "zk86b2d4f1a7"
down_revision: str | None = "zj75a1c3b8e2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("extratos_bancarios", sa.Column("hash_arquivo", sa.String(length=64), nullable=True))
    op.create_unique_constraint("uq_extrato_bancario_hash", "extratos_bancarios", ["organizacao_id", "hash_arquivo"])


def downgrade() -> None:
    op.drop_constraint("uq_extrato_bancario_hash", "extratos_bancarios", type_="unique")
    op.drop_column("extratos_bancarios", "hash_arquivo")
