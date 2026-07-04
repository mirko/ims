from datetime import date, datetime, timezone

from dateutil.relativedelta import relativedelta
from sqlalchemy import JSON, Boolean, Date, DateTime, SmallInteger, Unicode
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .meta import Base


def utcnow() -> datetime:
    """Naive UTC timestamp. All datetimes are stored naive in UTC; SQLite
    has no timezone-aware type and mixing naive/aware values breaks
    comparisons."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    username: Mapped[str] = mapped_column(Unicode(64), unique=True)
    # Argon2id hash (includes salt and parameters)
    password_hash: Mapped[str] = mapped_column(Unicode(256))
    admin: Mapped[bool] = mapped_column(Boolean, default=False)

    invoice_nr_generator_id: Mapped[str | None] = mapped_column(Unicode(8))
    invoice_nr_pattern_per_client: Mapped[bool] = mapped_column(Boolean, default=False)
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
    defaults: Mapped[dict | None] = mapped_column(JSON)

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

    # -- derived values ----------------------------------------------------

    @property
    def name_full(self) -> str | None:
        if self.entity and self.name_first:
            return f"{self.name_first} {self.name}"
        return self.name

    @property
    def last_invoice(self):
        return self.invoices[-1] if self.invoices else None

    @property
    def date_issued_last(self):
        last = self.last_invoice
        return last.date_issued if last else None

    # Fields that must be configured before invoices can be issued.
    SETUP_FIELDS = (
        "name",
        "street",
        "house_nr",
        "zip_code",
        "city",
        "country_id",
        "entity",
        "currency",
        "invoice_nr_generator_id",
        "locale_invoices",
        "date_businessyear_start",
    )

    @property
    def set_up(self) -> bool:
        return all(getattr(self, f) is not None for f in self.SETUP_FIELDS)

    def businessyear_start_for(self, day: date) -> date | None:
        """Start of the business year that contains `day` (handles business
        years not aligned to calendar years)."""
        if not self.date_businessyear_start:
            return None
        delta_years = relativedelta(day, self.date_businessyear_start).years
        candidate = self.date_businessyear_start + relativedelta(years=delta_years)
        if candidate > day:
            # day lies before this year's anniversary
            candidate -= relativedelta(years=1)
        return candidate

    @property
    def date_current_businessyear_start(self) -> date | None:
        return self.businessyear_start_for(date.today())

    @property
    def businessyear_active(self) -> bool:
        """True once at least one non-cancelled invoice exists in the current
        business year; critical settings are frozen then."""
        if not self.last_invoice or not self.date_current_businessyear_start:
            return False
        any_effective = any(
            not inv.cancels and not inv.cancelled for inv in self.invoices
        )
        if not any_effective or not self.last_invoice.date_issued:
            return False
        return (
            self.last_invoice.date_issued.date()
            >= self.date_current_businessyear_start
        )
