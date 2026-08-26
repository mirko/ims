from datetime import datetime

from sqlalchemy import JSON, DateTime, ForeignKey, SmallInteger, Unicode, UnicodeText
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .meta import Base
from .user import utcnow


class Client(Base):
    __tablename__ = "clients"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    name: Mapped[str] = mapped_column(Unicode(64))
    name_first: Mapped[str | None] = mapped_column(Unicode(64))
    # 0 = organisation, 1 = male, 2 = female
    entity: Mapped[int] = mapped_column(SmallInteger, default=0)
    street: Mapped[str | None] = mapped_column(Unicode(64))
    house_nr: Mapped[str | None] = mapped_column(Unicode(8))
    zip_code: Mapped[str | None] = mapped_column(Unicode(8))
    city: Mapped[str | None] = mapped_column(Unicode(64))
    country_id: Mapped[str | None] = mapped_column(Unicode(2))
    phone: Mapped[str | None] = mapped_column(Unicode(64))
    mobile: Mapped[str | None] = mapped_column(Unicode(64))
    email: Mapped[str | None] = mapped_column(Unicode(64))
    # VAT identification number; required for reverse-charge invoices
    vat_id: Mapped[str | None] = mapped_column(Unicode(32))
    # e-invoice buyer reference (EN 16931 BT-10; Leitweg-ID for public-
    # sector clients, any agreed reference for B2B) - mandatory in the
    # XRechnung CIUS, hence required at issue while user.einvoice is on
    buyer_reference: Mapped[str | None] = mapped_column(Unicode(64))
    # USt-IdNr. verification via the BZSt eVatR qualified confirmation
    # (§ 18e UStG; user-triggered, never implicit - the ONE outbound
    # call IMS can make). Status: verified | unverified | failed; the
    # full BZSt response is archived for documentation; any edit to the
    # id, name or address resets all three (stale proof is no proof)
    vat_check_status: Mapped[str | None] = mapped_column(Unicode(16))
    vat_check_at: Mapped[datetime | None] = mapped_column(DateTime)
    vat_check_result: Mapped[dict | None] = mapped_column(JSON)
    # internal note: IMS-only, never on documents - one idiom across the
    # schema (invoices/text_presets/item_presets carry the same column;
    # renamed from gen1's "notes" for exactly that consistency)
    comment: Mapped[str | None] = mapped_column(UnicodeText)
    # per-client override of the invoice-e-mail subject/body. Empty = use
    # the built-in localized default (language derived from country_id,
    # English fallback). The send dialog pre-fills from here and stays
    # editable per send; ::placeholder:: substitution applies like prose.
    email_subject: Mapped[str | None] = mapped_column(Unicode(256))
    email_body: Mapped[str | None] = mapped_column(UnicodeText)
    date_created: Mapped[datetime] = mapped_column(
        DateTime, default=utcnow
    )

    user = relationship("User", back_populates="clients")
    invoices = relationship("Invoice", viewonly=True, back_populates="client")

    @property
    def name_full(self) -> str:
        if self.entity and self.name_first:
            return f"{self.name_first} {self.name}"
        return self.name
