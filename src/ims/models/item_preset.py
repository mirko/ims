from datetime import datetime
from decimal import Decimal

from sqlalchemy import JSON, Boolean, DateTime, ForeignKey, Numeric, Unicode, UnicodeText, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .meta import Base
from .user import utcnow


class ItemPreset(Base):
    """A named prefill for one invoice item (description, amount, VAT rate)
    plus optional column-header captions. Like text presets, purely a
    form-fill helper: choosing one copies values into an item row and - if
    the invoice has none yet - proposes its headers; nothing on the invoice
    references the preset afterwards. The headers CONTENT is the item
    "type": the form only offers presets whose captions match the ones
    already on the invoice (same-type rule, see ARCHITECTURE.md)."""

    __tablename__ = "item_presets"
    __table_args__ = (UniqueConstraint("user_id", "name"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    name: Mapped[str] = mapped_column(Unicode(64))
    # language or full locale; matched against the invoice locale by
    # language part, like text presets
    language: Mapped[str] = mapped_column(Unicode(16))

    desc: Mapped[str | None] = mapped_column(UnicodeText)
    amount: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    # how `amount` is meant: False = net, True = gross (converted into the
    # form's entry mode on insertion, using the row's VAT rate)
    gross: Mapped[bool] = mapped_column(Boolean, default=False)
    # prefill for the item's VAT rate dropdown - adjustable as usual
    vat_perc: Mapped[Decimal | None] = mapped_column(Numeric(5, 2))
    # UN/ECE Rec 20 unit of measure prefill (e-invoice BT-130)
    unit: Mapped[str | None] = mapped_column(Unicode(8))
    # column captions {quantity, desc, amount} - free text, all optional;
    # empty dict = untyped preset (usable on any invoice, proposes nothing)
    headers: Mapped[dict] = mapped_column(JSON, default=dict)
    # type-level default: inserting this preset as an invoice's FIRST item
    # switches the quantities mode on (a default, not a lock - the form
    # checkbox stays the user's)
    quantities: Mapped[bool] = mapped_column(Boolean, default=True)
    # internal note about this preset: IMS-only, never part of any
    # document (desc is what prints - this is what the desc is not)
    comment: Mapped[str | None] = mapped_column(UnicodeText)

    date_created: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    user = relationship("User", back_populates="item_presets")
