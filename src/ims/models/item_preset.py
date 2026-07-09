from datetime import datetime

from sqlalchemy import JSON, Boolean, DateTime, ForeignKey, Unicode, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .meta import Base
from .user import utcnow


class ItemPreset(Base):
    """A named prefill for one or more invoice items (description, amount,
    VAT rate per row) plus optional column-header captions. Like text presets, purely a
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

    # the item rows this preset inserts: [{desc, amount, vat_perc}, ...].
    # Amounts ride as strings (JSON has no Decimal); validated as decimals
    # in the schema. desc is required per row, amount and vat_perc are
    # prefills (blank = fill in on the invoice). May be empty: a rows-less
    # preset still carries captions/quantities as a type opener.
    items: Mapped[list] = mapped_column(JSON, default=list)
    # how the rows' amounts are meant: False = net, True = gross - ONE
    # meaning per preset (mirrors the invoice form's single entry mode);
    # converted on insertion using each row's VAT rate
    gross: Mapped[bool] = mapped_column(Boolean, default=False)
    # column captions {quantity, desc, amount} - free text, all optional;
    # empty dict = untyped preset (usable on any invoice, proposes nothing)
    headers: Mapped[dict] = mapped_column(JSON, default=dict)
    # type-level default: inserting this preset as an invoice's FIRST item
    # switches the quantities mode on (a default, not a lock - the form
    # checkbox stays the user's)
    quantities: Mapped[bool] = mapped_column(Boolean, default=True)

    date_created: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    user = relationship("User", back_populates="item_presets")
