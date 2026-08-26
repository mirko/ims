from datetime import date, datetime, time, timezone

from sqlalchemy import JSON, Boolean, Date, DateTime, SmallInteger, Unicode
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .meta import Base


def utcnow() -> datetime:
    """Naive UTC timestamp. All datetimes are stored naive in UTC; SQLite
    has no timezone-aware type and mixing naive/aware values breaks
    comparisons."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _anniversary(anchor: date, year: int) -> date:
    """The anchor's anniversary in `year`. Exact for every valid anchor:
    Feb 29 is rejected at input (schemas/user.py), because it has no
    anniversary in three out of four years; should one reach the database
    anyway, this raises ValueError rather than silently picking an
    arbitrary convention for the books."""
    return anchor.replace(year=year)


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    username: Mapped[str] = mapped_column(Unicode(64), unique=True)
    # Argon2id hash (includes salt and parameters)
    password_hash: Mapped[str] = mapped_column(Unicode(256))
    admin: Mapped[bool] = mapped_column(Boolean, default=False)

    invoice_nr_generator_id: Mapped[str | None] = mapped_column(Unicode(8))
    locale_interface: Mapped[str | None] = mapped_column(Unicode(16))
    locale_invoices: Mapped[str | None] = mapped_column(Unicode(16))
    currency: Mapped[str | None] = mapped_column(Unicode(3))
    vats_id: Mapped[str | None] = mapped_column(Unicode(2))

    name: Mapped[str | None] = mapped_column(Unicode(64))
    name_first: Mapped[str | None] = mapped_column(Unicode(64))
    # 0 = organisation, 1 = male, 2 = female (kept from gen1)
    entity: Mapped[int | None] = mapped_column(SmallInteger)
    street: Mapped[str | None] = mapped_column(Unicode(64))
    house_nr: Mapped[str | None] = mapped_column(Unicode(8))
    zip_code: Mapped[str | None] = mapped_column(Unicode(8))
    city: Mapped[str | None] = mapped_column(Unicode(64))
    country_id: Mapped[str | None] = mapped_column(Unicode(2))
    email: Mapped[str | None] = mapped_column(Unicode(64))
    # optional contact details for template letterheads
    www: Mapped[str | None] = mapped_column(Unicode(64))
    phone: Mapped[str | None] = mapped_column(Unicode(64))
    mobile: Mapped[str | None] = mapped_column(Unicode(64))
    # Issuer tax identifiers. Every invoice must carry exactly one
    # (§ 14 Abs. 4 Nr. 2 UStG; § 34a UStDV for small-business invoices),
    # resolved at issue time as vat_id > ku_id (small business only) >
    # tax_number - see issuing.resolve_tax_ids().
    tax_number: Mapped[str | None] = mapped_column(Unicode(32))
    vat_id: Mapped[str | None] = mapped_column(Unicode(32))
    # Kleinunternehmer-Identifikationsnummer (EU small business scheme,
    # since 2025); a lawful invoice identifier only under § 34a UStDV
    ku_id: Mapped[str | None] = mapped_column(Unicode(32))
    # payment details shown on invoices (optional; SEPA "IBAN-only"
    # rules make the BIC optional even for cross-border EU payments)
    bank_name: Mapped[str | None] = mapped_column(Unicode(64))
    iban: Mapped[str | None] = mapped_column(Unicode(34))
    bic: Mapped[str | None] = mapped_column(Unicode(11))
    # Zahlungsziel: default payment term in days; each invoice stores its
    # resolved due date and may override this
    default_payment_days: Mapped[int] = mapped_column(SmallInteger, default=14)
    # whether new invoices carry a due date at all by default; per invoice
    # overridable (an invoice without one is never "overdue")
    default_due_notice: Mapped[bool] = mapped_column(Boolean, default=True)
    # issue e-invoices (ZUGFeRD XRECHNUNG profile: PDF/A-3 with embedded
    # XRechnung-conformant CII XML). Default OFF; when on, additional
    # data becomes mandatory at issue time (client e-mail and buyer
    # reference, own phone and IBAN, pdfa3-capable template) - the duty
    # is per transaction, so this is NOT part of the year-frozen set
    einvoice: Mapped[bool] = mapped_column(Boolean, default=False)
    # "issued" = Soll-Versteuerung (§ 16 UStG, the statutory default),
    # "paid" = Ist-Versteuerung (§ 20 UStG, on application). Decides which
    # date places an invoice in a business year for the year exports and
    # summaries; numbering and document content never depend on it.
    taxation_basis: Mapped[str] = mapped_column(
        Unicode(8), default="issued", server_default="issued"
    )
    defaults: Mapped[dict | None] = mapped_column(JSON)

    # Outbound e-mail (SMTP). All optional: email is OFF unless a host and
    # an encryption mode are set. smtp_encryption is one of "none" /
    # "starttls" / "ssltls"; the password is stored as-is (SMTP AUTH needs
    # the cleartext) - the API never dumps it back (see schemas/user.py).
    smtp_host: Mapped[str | None] = mapped_column(Unicode(128))
    smtp_port: Mapped[int | None] = mapped_column(SmallInteger)
    smtp_encryption: Mapped[str | None] = mapped_column(Unicode(8))
    smtp_username: Mapped[str | None] = mapped_column(Unicode(128))
    smtp_password: Mapped[str | None] = mapped_column(Unicode(256))
    # BCC every sent invoice to the user's own address (their records copy)
    smtp_bcc_self: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="0"
    )

    date_created: Mapped[datetime] = mapped_column(
        DateTime, default=utcnow
    )
    date_businessyear_start: Mapped[date | None] = mapped_column(Date)

    # Issued (non-draft) invoices, oldest first.
    invoices = relationship(
        "Invoice",
        order_by="asc(Invoice.date_issued)",
        primaryjoin="and_(Invoice.user_id == User.id, Invoice.draft == False)",
        cascade="all, delete-orphan",
        back_populates="user",
    )
    clients = relationship(
        "Client", cascade="all, delete-orphan", back_populates="user"
    )
    text_presets = relationship(
        "TextPreset", cascade="all, delete-orphan", back_populates="user"
    )
    item_presets = relationship(
        "ItemPreset", cascade="all, delete-orphan", back_populates="user"
    )

    # -- derived values ----------------------------------------------------

    @property
    def name_full(self) -> str | None:
        if self.entity and self.name_first:
            return f"{self.name_first} {self.name}"
        return self.name

    @property
    def last_invoice(self):
        """Chronologically last issued invoice (dashboard semantics:
        business-year rollover detection). NOT the deletion rule - see
        deletable_invoice."""
        return self.invoices[-1] if self.invoices else None

    @property
    def deletable_invoice(self):
        """The invoice holding the HIGHEST claimed sequence position of
        the current business year - the only one whose deletion can hand
        its position back to the counter. date_issued is caller-chosen
        within the year, so chronology is the wrong axis."""
        start = self.date_current_businessyear_start
        if start is None:
            return None
        candidates = [
            inv for inv in self.invoices
            if inv.seq_position is not None
            and inv.date_issued is not None
            and inv.date_issued.date() >= start
        ]
        return max(candidates, key=lambda inv: inv.seq_position, default=None)

    @property
    def date_issued_last(self):
        last = self.last_invoice
        return last.date_issued if last else None

    # Fields that must be configured before invoices can be issued.
    # tax_number is among them: every German business has a Finanzamt-
    # issued Steuernummer, and with it present the identifier resolution
    # (issuing.resolve_tax_ids) always has a lawful fallback -
    # the EU identifiers (vat_id / ku_id) are optional extras.
    SETUP_FIELDS = (
        "name",
        "street",
        "house_nr",
        "zip_code",
        "city",
        "country_id",
        "entity",
        "currency",
        "tax_number",
        "invoice_nr_generator_id",
        "locale_invoices",
        "date_businessyear_start",
    )

    @property
    def set_up(self) -> bool:
        return all(getattr(self, f) is not None for f in self.SETUP_FIELDS)

    # Business-year arithmetic. All boundaries derive from the anchor
    # (date_businessyear_start) via explicit anniversaries - never from a
    # previously derived start and never via relativedelta year addition.
    # Rationale: dateutil clamps `Feb 29 + 1 year` to Feb 28, and a window
    # computed from a clamped start ends one day before the anniversary in
    # the year the leap day returns; start_for() and the counter window
    # then disagree about that day (verified: anchor 2024-02-29 breaks on
    # 2028-02-28). Anchoring every anniversary removes the drift; Feb 29
    # anchors themselves are rejected at input (schemas/user.py).

    def businessyear_start_for(self, day: date) -> date | None:
        """Start of the business year that contains `day` (business years
        may start on any day, not just Jan 1)."""
        if not self.date_businessyear_start:
            return None
        candidate = _anniversary(self.date_businessyear_start, day.year)
        if candidate > day:
            candidate = _anniversary(self.date_businessyear_start, day.year - 1)
        return candidate

    def businessyear_start_after(self, start: date) -> date:
        """First day of the following business year; the exclusive upper
        bound of the business year beginning at `start`."""
        return _anniversary(self.date_businessyear_start, start.year + 1)

    def businessyear_window(self, start_year: int) -> tuple[date, date]:
        """[start, end) of the business year LABELLED by the year its
        anniversary falls in (the same label numbering derives its
        prefix from). Unset anchor: plain calendar year."""
        if not self.date_businessyear_start:
            return date(start_year, 1, 1), date(start_year + 1, 1, 1)
        start = _anniversary(self.date_businessyear_start, start_year)
        return start, self.businessyear_start_after(start)

    @property
    def date_current_businessyear_start(self) -> date | None:
        return self.businessyear_start_for(date.today())

    @property
    def date_next_businessyear_start(self) -> date | None:
        start = self.date_current_businessyear_start
        return self.businessyear_start_after(start) if start else None

    @property
    def businessyear_active(self) -> bool:
        """True while at least one effective invoice - neither a
        cancellation nor cancelled - was issued in the CURRENT business
        year; the business-essential settings are frozen then.

        Scoped to the current year on purpose: gen1 tested "any effective
        invoice ever" plus "last invoice in the current year", which froze
        the settings e.g. when the current year contained only the
        cancellation of a previous year's invoice. Fully cancelling
        everything issued this year reopens the settings (the gen1 repair
        flow); numbering integrity does not depend on this flag - the
        sequence counter keeps counting cancellations and all."""
        start = self.date_current_businessyear_start
        if start is None:
            return False
        lo = datetime.combine(start, time.min)
        hi = datetime.combine(self.businessyear_start_after(start), time.min)
        return any(
            inv.date_issued is not None
            and lo <= inv.date_issued < hi
            and not inv.cancels
            and not inv.cancelled
            for inv in self.invoices
        )
