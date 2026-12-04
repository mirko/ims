from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    JSON,
    LargeBinary,
    Numeric,
    String,
    Unicode,
    UnicodeText,
)
from sqlalchemy.orm import Mapped, backref, mapped_column, relationship

from .meta import Base
from .user import utcnow

TWO_PLACES = Decimal("0.01")


class InvoiceItem(Base):
    __tablename__ = "invoice_items"

    id: Mapped[int] = mapped_column(primary_key=True)
    invoice_id: Mapped[int] = mapped_column(ForeignKey("invoices.id"))
    pos: Mapped[int | None] = mapped_column(Integer)
    desc: Mapped[str] = mapped_column(UnicodeText)
    # net amount; may be negative (cancellations). With a quantity set
    # this is the price PER UNIT and the line total derives from it -
    # all-or-nothing per invoice (schema-enforced): either every item
    # carries a quantity or none does
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    quantity: Mapped[Decimal | None] = mapped_column(Numeric(10, 3))
    # UN/ECE Rec 20 unit of measure (e-invoice BT-130, refdata.units());
    # NULL = unstated, the e-invoice mapping defaults to C62 ("one")
    unit: Mapped[str | None] = mapped_column(Unicode(8))
    vat_perc: Mapped[Decimal | None] = mapped_column(Numeric(5, 2))

    invoice = relationship("Invoice", back_populates="items")

    @property
    def no_vat(self) -> bool:
        return not self.vat_perc

    @property
    def line_total(self) -> Decimal:
        """Net line amount: quantity x unit price, rounded per line so the
        printed invoice recomputes exactly; without a quantity the entered
        amount IS the line."""
        if self.quantity is None:
            return self.amount
        return (self.quantity * self.amount).quantize(TWO_PLACES)

    @property
    def vat_abs(self) -> Decimal | None:
        if self.no_vat:
            return None
        return (self.line_total * self.vat_perc / 100).quantize(TWO_PLACES)

    @property
    def amount_gross(self) -> Decimal:
        if self.no_vat:
            return self.line_total
        return (self.line_total + self.vat_abs).quantize(TWO_PLACES)


class Invoice(Base):
    __tablename__ = "invoices"
    # structural backstop for the freeze contract: drafts are raw
    # stencils and can never carry issued-only artifacts. The inverse
    # (issued implies number/final) stays pipeline-enforced - it cannot
    # be a row CHECK because issuing legitimately flushes the row before
    # the number exists (cancellation cancels_id materialisation)
    __table_args__ = (
        CheckConstraint(
            "NOT (draft AND number IS NOT NULL)", name="ck_draft_no_number"
        ),
        CheckConstraint(
            "NOT (draft AND final IS NOT NULL)", name="ck_draft_no_final"
        ),
        CheckConstraint(
            "NOT (draft AND date_cleared IS NOT NULL)", name="ck_draft_not_cleared"
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    # nullable: DRAFTS may exist without a recipient; issuing requires one
    client_id: Mapped[int | None] = mapped_column(ForeignKey("clients.id"))

    template_id: Mapped[str | None] = mapped_column(String(8))
    nr_generator_id: Mapped[str | None] = mapped_column(String(8))
    # Denormalised on purpose (as in gen1): the number and net amount are
    # frozen at issue time and must never silently change afterwards.
    number: Mapped[str | None] = mapped_column(String(64))
    # the position claimed from the business year's numbering counter at
    # issue time. "Which invoice is deletable" derives from THIS, not from
    # date_issued: the issue date is caller-chosen within the year, so the
    # chronologically last invoice need not hold the last claimed position
    # - releasing the wrong one would corrupt the counter
    seq_position: Mapped[int | None] = mapped_column(Integer)
    amount: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    # invoice-level VAT; only used when there are no items
    vat_perc: Mapped[Decimal | None] = mapped_column(Numeric(5, 2))
    # why VAT appears or is absent (see refdata.VAT_TREATMENTS); decides
    # the mandatory notice the rendered invoice must carry
    vat_treatment: Mapped[str] = mapped_column(String(32), default="standard")

    salutation: Mapped[str | None] = mapped_column(UnicodeText)
    body: Mapped[str | None] = mapped_column(UnicodeText)
    footer: Mapped[str | None] = mapped_column(UnicodeText)
    valediction: Mapped[str | None] = mapped_column(UnicodeText)
    # payment-terms wording ("Zahlbar bis ::date_due::."); raw until issue,
    # cleared when the invoice deliberately states no due date
    payment_terms: Mapped[str | None] = mapped_column(UnicodeText)
    signature: Mapped[str | None] = mapped_column(UnicodeText)
    # frozen column captions {quantity, desc, amount} for the item table
    # (from an item preset or typed into the form's header row); NULL = no
    # header row prints. Invoice-level because items are same-type per
    # invoice today (headers content IS the type); moves per-group if
    # mixed-type templates ever arrive. Frozen like amount: catalog edits
    # must never change issued documents.
    item_headers: Mapped[dict | None] = mapped_column(JSON)
    # internal note about this specific invoice: IMS-only, never part of
    # the render context or any document, no placeholder substitution,
    # not copied to cancellations or periodic-issued invoices
    comment: Mapped[str | None] = mapped_column(UnicodeText)
    # e-invoice groundwork (EN 16931): an invoice entered as ONE SUM has
    # no items, but the XML requires at least one line with an item name
    # (BT-153) - this is that name (the synthetic line: quantity 1, unit
    # LS "lump sum"). Not rendered on paper/PDF documents.
    amount_desc: Mapped[str | None] = mapped_column(UnicodeText)
    # e-invoice references, part of the XML only and never printed:
    # BT-10 buyer reference (routing; the Leitweg-ID for public-sector
    # buyers) and BT-13 purchase order reference (the buyer's order
    # number). The client carries a DEFAULT buyer reference; on a draft a
    # NULL buyer reference means "the client's default at issue time".
    # issue() freezes the resolved value - and clears both when the
    # invoice is issued without e-invoicing (not part of that document).
    buyer_reference: Mapped[str | None] = mapped_column(Unicode(64))
    order_reference: Mapped[str | None] = mapped_column(Unicode(64))
    # the structured e-invoice document (EN 16931 CII XML), frozen at
    # issue like `final` once generation lands - schema prepared ahead
    einvoice: Mapped[bytes | None] = mapped_column(LargeBinary)

    # when THIS DOCUMENT came into being: set at row creation and reset
    # at issue time when a draft is consumed - the issued invoice is a new
    # document, not the draft it evolved from
    date_created: Mapped[datetime] = mapped_column(
        DateTime, default=utcnow
    )
    date_issued: Mapped[datetime | None] = mapped_column(DateTime)
    date_cleared: Mapped[datetime | None] = mapped_column(DateTime)
    date_service_start: Mapped[date | None] = mapped_column(Date)
    date_service_end: Mapped[date | None] = mapped_column(Date)
    # Zahlungsziel resolved to a concrete date at issue time (explicit
    # override or date_issued + the user's default_payment_days); stored
    # per invoice so unpaid-and-due invoices can be filtered later.
    # Cancellations carry no due date.
    date_due: Mapped[date | None] = mapped_column(Date)
    # when to (re-)offer creating a payment reminder: initialized at
    # issue to date_due, or - for invoices deliberately issued without
    # one - to date_issued + 30 days (the latest point default begins by
    # law, § 286 Abs. 3 BGB; § 271: due immediately). Snoozing bumps it,
    # creating a notice bumps it, NULL = muted ("never remind").
    remind_after: Mapped[date | None] = mapped_column(Date)

    # intermediate representation the render produced (e.g. LaTeX
    # source; renamed from gen1's "code") and the final document (PDF)
    intermediate: Mapped[str | None] = mapped_column(UnicodeText)
    final: Mapped[bytes | None] = mapped_column(LargeBinary)
    draft: Mapped[bool] = mapped_column(Boolean, default=True)

    # self-reference: a cancellation invoice points at the invoice it
    # cancels; unique, so an invoice can be cancelled exactly once even if
    # two cancel requests race past the application-level check
    cancels_id: Mapped[int | None] = mapped_column(
        ForeignKey("invoices.id"), unique=True
    )
    cancelled = relationship(
        "Invoice",
        viewonly=True,
        uselist=False,
        backref=backref("cancels", viewonly=True, uselist=False, remote_side=[id]),
    )

    user = relationship("User", back_populates="invoices")
    client = relationship("Client", back_populates="invoices")
    items = relationship(
        "InvoiceItem",
        cascade="all, delete-orphan",
        back_populates="invoice",
        order_by="InvoiceItem.pos",
    )
    payment_notices = relationship(
        "PaymentNotice",
        cascade="all, delete-orphan",
        back_populates="invoice",
        order_by="PaymentNotice.date_created",
    )

    # -- derived values ----------------------------------------------------

    @property
    def template(self):
        """The template plugin used for this invoice (None if the plugin is
        no longer registered)."""
        from ..plugins import INVOICE_TEMPLATES

        return INVOICE_TEMPLATES.get(self.template_id)

    @property
    def nr_generator(self):
        from ..plugins import NUMBER_GENERATORS

        return NUMBER_GENERATORS.get(self.nr_generator_id)

    @property
    def no_vat(self) -> bool:
        if self.items:
            return all(item.no_vat for item in self.items)
        return not self.vat_perc

    @property
    def notice_count(self) -> int:
        return len(self.payment_notices)

    @property
    def last_notice_name(self) -> str | None:
        """Name of the most recent payment notice ("1. Mahnung", ...) -
        the only notion of an escalation level (see PaymentNotice)."""
        return self.payment_notices[-1].name if self.payment_notices else None

    @property
    def with_quantities(self) -> bool:
        """Derived, like no_vat: quantities are all-or-nothing across the
        items (schema-enforced), so any item having one means the invoice
        uses them."""
        return any(item.quantity is not None for item in self.items)

    @property
    def vat_abs(self):
        """Absolute VAT. With items: dict of vat percentage -> absolute VAT
        (multiple rates may occur); without: a single Decimal or None."""
        if self.no_vat:
            return None
        if self.items:
            vats: dict[Decimal, Decimal] = {}
            for item in self.items:
                if item.vat_perc:
                    key = item.vat_perc
                    vats[key] = (vats.get(key, Decimal(0)) + item.vat_abs).quantize(
                        TWO_PLACES
                    )
            return vats
        # drafts may lack an amount (stencils, "an empty draft is legal"):
        # no amount means no VAT figure, not a crash on dump
        if self.amount is None:
            return None
        return (self.amount * self.vat_perc / 100).quantize(TWO_PLACES)

    @property
    def amount_gross(self) -> Decimal | None:
        # ADDITIVE by construction (net + quantized VAT), never an
        # independent net*(1+r) rounding: the printed invoice states net,
        # VAT and gross, and those three must sum exactly - two separately
        # rounded computations are only incidentally consistent.
        if self.amount is None:
            return None
        if self.items:
            total = sum((item.amount_gross for item in self.items), Decimal(0))
            return total.quantize(TWO_PLACES)
        if self.vat_perc:
            return (self.amount + self.vat_abs).quantize(TWO_PLACES)
        return self.amount


# The invoice number must be unique per user among issued (non-draft)
# invoices. (gen1 had a UniqueConstraint(number, draft) that never made it
# into the schema.)
Index(
    "uq_invoices_user_number",
    Invoice.user_id,
    Invoice.number,
    unique=True,
    sqlite_where=Invoice.draft.is_(False),
)
