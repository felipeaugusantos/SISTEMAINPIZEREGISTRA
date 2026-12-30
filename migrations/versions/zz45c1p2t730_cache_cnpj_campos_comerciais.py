"""regime tributario (simples/mei) e quadro de socios no cache CNPJ

Revision ID: zz45c1p2t730
Revises: zj75a1c3b8e2

Pedido do Radar comercial (30/12/2026): o cache nacional passa a guardar o
regime tributario (arquivos Simples.zip: Simples Nacional e MEI) e o quadro de
socios (Socios0..9.zip), que a RFB publica e que hoje nao sao lidos.

Sem backfill aqui: a proxima importacao preenche. Para preencher sem baixar de
novo, rode o ETL com o cache de disco do periodo preservado (os ZIPs ficam em
rfb_cnpj_cache/<periodo>/ enquanto a importacao nao termina com sucesso).
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "zz45c1p2t730"
down_revision: str | None = "zj75a1c3b8e2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


COLUNAS = (
    ("simples", sa.Boolean()),
    ("mei", sa.Boolean()),
)


def upgrade() -> None:
    for nome, tipo in COLUNAS:
        op.add_column(
            "cache_estabelecimentos_rfb",
            sa.Column(nome, tipo, nullable=True),
        )
    op.create_table(
        "cache_socios_rfb",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("cnpj_basico", sa.String(length=8), nullable=False),
        sa.Column("identificador_socio", sa.String(length=1), nullable=True),
        sa.Column("nome_socio", sa.String(length=200), nullable=True),
        sa.Column("cnpj_cpf_socio", sa.String(length=14), nullable=True),
        sa.Column("qualificacao_socio", sa.String(length=10), nullable=True),
        sa.Column("data_entrada_sociedade", sa.Date(), nullable=True),
        sa.Column("pais", sa.String(length=10), nullable=True),
        sa.Column("representante_legal", sa.String(length=14), nullable=True),
        sa.Column("nome_representante", sa.String(length=200), nullable=True),
        sa.Column("qualificacao_representante", sa.String(length=10), nullable=True),
        sa.Column("faixa_etaria", sa.String(length=2), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_cache_socios_rfb_cnpj_basico", "cache_socios_rfb", ["cnpj_basico"]
    )


def downgrade() -> None:
    op.drop_index("ix_cache_socios_rfb_cnpj_basico", table_name="cache_socios_rfb")
    op.drop_table("cache_socios_rfb")
    for nome, _tipo in reversed(COLUNAS):
        op.drop_column("cache_estabelecimentos_rfb", nome)
