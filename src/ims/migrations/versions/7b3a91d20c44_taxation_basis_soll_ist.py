"""taxation basis (Soll-/Ist-Versteuerung)

users.taxation_basis: "issued" (Besteuerung nach vereinbarten Entgelten,
§ 16 UStG - the statutory default) or "paid" (nach vereinnahmten
Entgelten, § 20 UStG, on application). Drives which date places an
invoice in a business year for the year exports and summaries; never
touches numbering or document content (see VAT.md).

Revision ID: 7b3a91d20c44
Revises: cdcd75cec101
Create Date: 2026-07-16
"""

import sqlalchemy as sa
from alembic import op

revision = '7b3a91d20c44'
down_revision = 'cdcd75cec101'
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table('users') as batch_op:
        batch_op.add_column(sa.Column(
            'taxation_basis', sa.Unicode(8), nullable=False,
            server_default='issued',
        ))


def downgrade() -> None:
    with op.batch_alter_table('users') as batch_op:
        batch_op.drop_column('taxation_basis')
