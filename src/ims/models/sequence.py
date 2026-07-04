from datetime import date

from sqlalchemy import Date, ForeignKey, Integer
from sqlalchemy.orm import Mapped, mapped_column

from .meta import Base


class InvoiceSequence(Base):
    """Gapless numbering counter, one row per user and business year.

    The sequence position for a new invoice is claimed by UPDATEing this
    row inside the same transaction that inserts the invoice. The UPDATE
    takes the write lock (row lock on PostgreSQL, database write lock on
    SQLite), so concurrent issuers serialize before the number is
    computed; if anything later fails, the rollback reverts counter and
    invoice together - no gaps, no reuse.

    Rows are created lazily on the first claim of a business year,
    initialised from the invoices already present, so databases from
    before this table keep their numbering seamlessly.
    """

    __tablename__ = "invoice_sequences"

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), primary_key=True)
    businessyear_start: Mapped[date] = mapped_column(Date, primary_key=True)
    # number of issued invoices in this business year so far
    last_seq: Mapped[int] = mapped_column(Integer, default=0)
