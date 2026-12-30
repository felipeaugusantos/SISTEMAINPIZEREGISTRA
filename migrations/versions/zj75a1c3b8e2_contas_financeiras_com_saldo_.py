"""contas financeiras com saldo, transferencias e ajustes

Revision ID: zj75a1c3b8e2
Revises: zi64e9f2a416

O financeiro nao guardava onde o dinheiro estava: o fluxo de caixa partia de um saldo
digitado a cada consulta. Esta migration cria:

- contas_financeiras: contas da organizacao (corrente, caixa...), com saldo inicial numa
  data. O saldo atual nao e gravado, e calculado (saldo inicial + baixas + movimentos).
- movimentos_conta_financeira: transferencias entre contas (duas linhas com o mesmo
  transferencia_id) e ajustes de saldo, com valor sinalizado.
- parcelas_financeiras.conta_id: conta onde a baixa foi feita (nula nas baixas antigas).

As duas tabelas novas seguem o isolamento por escritorio (RLS) das demais. O downgrade
descarta contas e movimentos; as parcelas e baixas continuam intactas.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "zj75a1c3b8e2"
down_revision: str | None = "zi64e9f2a416"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TENANT = "NULLIF(current_setting('app.organizacao_id', true), '')::bigint"
SUPER = "current_setting('app.superadmin', true) = 'true'"


def _rls(tabela: str) -> None:
    op.execute(f'ALTER TABLE "{tabela}" ENABLE ROW LEVEL SECURITY')
    op.execute(f'ALTER TABLE "{tabela}" FORCE ROW LEVEL SECURITY')
    op.execute(
        f'CREATE POLICY tenant_isolation ON "{tabela}" '
        f"USING ({SUPER} OR organizacao_id = {TENANT}) "
        f"WITH CHECK ({SUPER} OR organizacao_id = {TENANT})"
    )
    op.execute(f'GRANT SELECT, INSERT, UPDATE, DELETE ON "{tabela}" TO inpi_app')


def upgrade() -> None:
    op.create_table(
        "contas_financeiras",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("organizacao_id", sa.BigInteger(), nullable=False),
        sa.Column("nome", sa.String(length=80), nullable=False),
        sa.Column("tipo", sa.String(length=20), nullable=False),
        sa.Column("saldo_inicial", sa.Numeric(precision=14, scale=2), nullable=False),
        sa.Column("data_saldo_inicial", sa.Date(), nullable=False),
        sa.Column("ativa", sa.Boolean(), nullable=False),
        sa.Column("criado_por", sa.String(length=254), nullable=False),
        sa.Column("criado_em", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint(
            "tipo IN ('corrente','poupanca','caixa','investimento','outra')", name="ck_conta_financeira_tipo"
        ),
        sa.ForeignKeyConstraint(["organizacao_id"], ["organizacoes.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("organizacao_id", "nome", name="uq_conta_financeira_org_nome"),
    )
    op.create_index(op.f("ix_contas_financeiras_ativa"), "contas_financeiras", ["ativa"], unique=False)
    op.create_index(
        op.f("ix_contas_financeiras_organizacao_id"), "contas_financeiras", ["organizacao_id"], unique=False
    )

    op.create_table(
        "movimentos_conta_financeira",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("organizacao_id", sa.BigInteger(), nullable=False),
        sa.Column("conta_id", sa.BigInteger(), nullable=False),
        sa.Column("data", sa.Date(), nullable=False),
        sa.Column("valor", sa.Numeric(precision=14, scale=2), nullable=False),
        sa.Column("tipo", sa.String(length=20), nullable=False),
        sa.Column("transferencia_id", sa.String(length=36), nullable=True),
        sa.Column("descricao", sa.String(length=240), nullable=False),
        sa.Column("criado_por", sa.String(length=254), nullable=False),
        sa.Column("criado_em", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("tipo IN ('transferencia','ajuste')", name="ck_movimento_conta_tipo"),
        sa.CheckConstraint("valor <> 0", name="ck_movimento_conta_valor_nao_zero"),
        sa.ForeignKeyConstraint(["conta_id"], ["contas_financeiras.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["organizacao_id"], ["organizacoes.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_movimento_conta_conta_data", "movimentos_conta_financeira", ["conta_id", "data"], unique=False)
    op.create_index(
        op.f("ix_movimentos_conta_financeira_organizacao_id"),
        "movimentos_conta_financeira",
        ["organizacao_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_movimentos_conta_financeira_transferencia_id"),
        "movimentos_conta_financeira",
        ["transferencia_id"],
        unique=False,
    )

    op.add_column("parcelas_financeiras", sa.Column("conta_id", sa.BigInteger(), nullable=True))
    op.create_index(op.f("ix_parcelas_financeiras_conta_id"), "parcelas_financeiras", ["conta_id"], unique=False)
    op.create_foreign_key(
        "fk_parcelas_financeiras_conta_id",
        "parcelas_financeiras",
        "contas_financeiras",
        ["conta_id"],
        ["id"],
        ondelete="SET NULL",
    )

    _rls("contas_financeiras")
    _rls("movimentos_conta_financeira")
    op.execute("GRANT USAGE, SELECT ON SEQUENCE contas_financeiras_id_seq TO inpi_app")
    op.execute("GRANT USAGE, SELECT ON SEQUENCE movimentos_conta_financeira_id_seq TO inpi_app")


def downgrade() -> None:
    op.drop_constraint("fk_parcelas_financeiras_conta_id", "parcelas_financeiras", type_="foreignkey")
    op.drop_index(op.f("ix_parcelas_financeiras_conta_id"), table_name="parcelas_financeiras")
    op.drop_column("parcelas_financeiras", "conta_id")
    op.drop_table("movimentos_conta_financeira")
    op.drop_table("contas_financeiras")
