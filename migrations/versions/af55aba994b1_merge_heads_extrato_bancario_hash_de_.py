"""merge heads: extrato bancario (hash de arquivo) + cache CNPJ (campos comerciais)

Revision ID: af55aba994b1
Revises: zk86b2d4f1a7, zz45c1p2t730
Create Date: 2027-01-02 09:52:35.768353
"""

from collections.abc import Sequence

revision: str = "af55aba994b1"
down_revision: str | None = ("zk86b2d4f1a7", "zz45c1p2t730")
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
