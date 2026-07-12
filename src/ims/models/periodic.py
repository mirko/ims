from datetime import date

from dateutil.relativedelta import relativedelta
from sqlalchemy import Boolean, Date, ForeignKey, Integer, SmallInteger, Unicode, UnicodeText
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .meta import Base


class Periodic(Base):
    """A recurring invoice: a draft invoice acting as template plus an
    interval. Only `date_first` is stored; every due date is derived from it
    to avoid drift at month ends (see gen1 notes)."""

    __tablename__ = "periodics"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    name: Mapped[str | None] = mapped_column(Unicode(128))
    template_id: Mapped[int] = mapped_column(ForeignKey("invoices.id"))
    # interval in months
    interval: Mapped[int] = mapped_column(SmallInteger)
    date_first: Mapped[date] = mapped_column(Date)
    times_issued: Mapped[int] = mapped_column(Integer, default=0)
    # False = invoice before the service period, True = after it
    pre_post: Mapped[bool] = mapped_column(Boolean, default=False)
    # internal note: IMS-only, never on documents (one idiom across the
    # schema - invoices/clients/presets carry the same column)
    comment: Mapped[str | None] = mapped_column(UnicodeText)

    # The template invoice must never be written through this relation.
    template = relationship("Invoice", viewonly=True)

    @property
    def date_issue(self) -> date | None:
        """Next due date, or None if nothing is due yet."""
        dt = self.date_first + relativedelta(
            months=self.times_issued * self.interval
            + (self.interval if self.pre_post else 0)
        )
        first_due = self.date_first + relativedelta(
            months=self.interval if self.pre_post else 0
        )
        if dt <= date.today() and first_due <= date.today():
            return dt
        return None

    @property
    def date_last(self) -> date | None:
        if not self.times_issued:
            return None
        return self.date_first + relativedelta(
            months=self.times_issued * self.interval
        )

    @property
    def date_service_start(self) -> date:
        return self.date_first + relativedelta(
            months=self.times_issued * self.interval
        )

    @property
    def date_service_end(self) -> date:
        return self.date_first + relativedelta(
            months=self.times_issued * self.interval + self.interval
        )
