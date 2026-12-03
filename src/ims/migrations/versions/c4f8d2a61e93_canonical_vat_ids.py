"""canonical VAT identifiers: strip separators, upper-case

Since this revision the schemas store users.vat_id and clients.vat_id in
canonical form (letters and digits only, upper-cased - see
schemas/validators.normalized_vat_id). This brings existing rows in line:
otherwise the first save of an untouched client would see its vat_id as
"changed" (stored "FR 40 303265045" vs submitted "FR40303265045") and
reset the stored BZSt verification. The identifier itself is unchanged,
so verification results stay valid. Identifiers that are blank after
stripping become NULL.

Downgrade is a no-op: the original separators are not recoverable, and
the canonical form is valid input for every earlier revision.

Revision ID: c4f8d2a61e93
Revises: b2e4a7c1d3f5
Create Date: 2026-12-03

"""
import re

from alembic import op
import sqlalchemy as sa


revision = 'c4f8d2a61e93'
down_revision = 'b2e4a7c1d3f5'
branch_labels = None
depends_on = None


def _canonical(value):
    if value is None:
        return None
    return re.sub(r"[^0-9A-Za-z]", "", value).upper() or None


def upgrade():
    bind = op.get_bind()
    for table in ("users", "clients"):
        rows = bind.execute(
            sa.text(f"SELECT id, vat_id FROM {table} WHERE vat_id IS NOT NULL")
        ).all()
        for row_id, vat_id in rows:
            canonical = _canonical(vat_id)
            if canonical != vat_id:
                bind.execute(
                    sa.text(f"UPDATE {table} SET vat_id = :v WHERE id = :i"),
                    {"v": canonical, "i": row_id},
                )


def downgrade():
    pass
