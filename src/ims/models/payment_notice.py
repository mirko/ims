from datetime import date, datetime

from sqlalchemy import Date, DateTime, ForeignKey, LargeBinary, String, Unicode
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .meta import Base
from .user import utcnow


class PaymentNotice(Base):
    """A payment reminder / Mahnung sent for an overdue invoice. Born
    frozen: only the rendered document and the frame data survive - the
    prose flows from a reminder-flagged text preset (or the catalog
    baseline) through rendering and lives on solely inside `final`. The
    NAME (taken from the preset, e.g. "Zahlungserinnerung", "1. Mahnung")
    is the only notion of an escalation level; the law prescribes neither
    form nor count (paragraph 286 BGB), so IMS does not invent an enum.

    Deliberately absent: any own amounts or interest (the letter chases
    exactly the original invoice's sum - default interest/damages are out
    of scope by decision), any invoice number (a notice is not an invoice
    and must never touch the numbering or VAT pipelines)."""

    __tablename__ = "payment_notices"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    invoice_id: Mapped[int] = mapped_column(ForeignKey("invoices.id"), index=True)

    name: Mapped[str] = mapped_column(Unicode(64))
    template_id: Mapped[str | None] = mapped_column(String(8))
    date_created: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    # the new payment deadline PRINTED in the letter (optional; the
    # letter omits its deadline sentence when absent). Not to be confused
    # with invoices.remind_after, which only schedules the next nag.
    date_deadline: Mapped[date | None] = mapped_column(Date)

    final: Mapped[bytes | None] = mapped_column(LargeBinary)

    user = relationship("User")
    invoice = relationship("Invoice", back_populates="payment_notices")
