"""e-mail sending: per-user SMTP config and per-client e-mail override

Adds outbound-e-mail support. All columns are nullable and default to
NULL, so the upgrade is data-preserving and email stays OFF for every
existing user until they configure SMTP.

Revision ID: b2e4a7c1d3f5
Revises: 1652e6cb0742
Create Date: 2026-07-22

"""
from alembic import op
import sqlalchemy as sa


revision = 'b2e4a7c1d3f5'
down_revision = '1652e6cb0742'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('users', sa.Column('smtp_host', sa.Unicode(length=128), nullable=True))
    op.add_column('users', sa.Column('smtp_port', sa.SmallInteger(), nullable=True))
    op.add_column('users', sa.Column('smtp_encryption', sa.Unicode(length=8), nullable=True))
    op.add_column('users', sa.Column('smtp_username', sa.Unicode(length=128), nullable=True))
    op.add_column('users', sa.Column('smtp_password', sa.Unicode(length=256), nullable=True))
    op.add_column('users', sa.Column('smtp_bcc_self', sa.Boolean(), nullable=False, server_default='0'))
    op.add_column('clients', sa.Column('email_subject', sa.Unicode(length=256), nullable=True))
    op.add_column('clients', sa.Column('email_body', sa.UnicodeText(), nullable=True))


def downgrade():
    op.drop_column('clients', 'email_body')
    op.drop_column('clients', 'email_subject')
    op.drop_column('users', 'smtp_bcc_self')
    op.drop_column('users', 'smtp_password')
    op.drop_column('users', 'smtp_username')
    op.drop_column('users', 'smtp_encryption')
    op.drop_column('users', 'smtp_port')
    op.drop_column('users', 'smtp_host')
