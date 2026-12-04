"""e-invoice references per invoice: buyer reference (BT-10), order no. (BT-13)

The buyer reference / Leitweg-ID was read from the client at issue time
and existed afterwards only inside the stored XML. It becomes an
invoice property (the client's value is now only the default), joined
by the buyer's order number (BT-13), which IMS did not emit before.

Data: issued e-invoices get the buyer reference they were actually sent
with, read back from their stored XML - NOT the client's current value,
which may have changed since. Plain invoices and drafts stay NULL (a
draft's NULL means "the client's default at issue time"). No order
number existed before, so order_reference starts NULL everywhere.

Downgrade drops both columns; the values of issued e-invoices remain in
their stored XML.

Revision ID: e7a1c3b5d9f2
Revises: c4f8d2a61e93
Create Date: 2026-12-04

"""
from xml.etree import ElementTree

from alembic import op
import sqlalchemy as sa


revision = 'e7a1c3b5d9f2'
down_revision = 'c4f8d2a61e93'
branch_labels = None
depends_on = None

RAM = "urn:un:unece:uncefact:data:standard:ReusableAggregateBusinessInformationEntity:100"


def _buyer_reference(xml: bytes):
    try:
        node = ElementTree.fromstring(xml).find(f".//{{{RAM}}}BuyerReference")
    except ElementTree.ParseError:
        return None
    if node is None or not (node.text or "").strip():
        return None
    return node.text.strip()[:64]


def upgrade():
    op.add_column('invoices', sa.Column('buyer_reference', sa.Unicode(length=64), nullable=True))
    op.add_column('invoices', sa.Column('order_reference', sa.Unicode(length=64), nullable=True))
    bind = op.get_bind()
    rows = bind.execute(
        sa.text("SELECT id, einvoice FROM invoices WHERE einvoice IS NOT NULL")
    ).all()
    for row_id, xml in rows:
        value = _buyer_reference(xml)
        if value is not None:
            bind.execute(
                sa.text("UPDATE invoices SET buyer_reference = :v WHERE id = :i"),
                {"v": value, "i": row_id},
            )


def downgrade():
    with op.batch_alter_table('invoices') as batch:
        batch.drop_column('order_reference')
        batch.drop_column('buyer_reference')
