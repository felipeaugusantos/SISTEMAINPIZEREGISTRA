"""E-mail de lead ativo deixa de ser único: uma oportunidade por marca.

O formulário público já abria uma nova oportunidade quando o mesmo contato
pedia outra marca, mas o índice único (h58f0d4c9e31) derrubava o envio com
erro 500. Leads sem e-mail (email = '') também colidiam entre si.

O downgrade recria o índice único e FALHA se já houver e-mails repetidos entre
leads ativos -- arquive ou una os repetidos antes; nada é apagado aqui.

Revision ID: zi64e9f2a416
Revises: zh53d8e1f305
"""

from alembic import op

revision = "zi64e9f2a416"
down_revision = "zh53d8e1f305"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_index("uq_leads_org_email_ativos", table_name="leads")
    op.execute(
        "CREATE INDEX ix_leads_org_email_ativos ON leads (organizacao_id, LOWER(email)) WHERE arquivado_em IS NULL"
    )


def downgrade() -> None:
    op.drop_index("ix_leads_org_email_ativos", table_name="leads")
    op.execute(
        "CREATE UNIQUE INDEX uq_leads_org_email_ativos "
        "ON leads (organizacao_id, LOWER(email)) WHERE arquivado_em IS NULL"
    )
