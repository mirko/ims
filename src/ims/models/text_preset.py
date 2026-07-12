from datetime import datetime

from sqlalchemy import JSON, Boolean, DateTime, ForeignKey, Unicode, UnicodeText, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .meta import Base
from .user import utcnow


class TextPreset(Base):
    """A named set of prose defaults (salutation/body/footer/valediction/
    signature) the user assigns while drafting an invoice. Presets are
    language-specific; the invoice form only offers presets whose language
    matches the invoice locale. Purely a form-fill helper: the chosen
    preset is NOT stored on the invoice (prose is frozen at issue time,
    provenance would turn misleading on the first hand edit - see
    ARCHITECTURE.md "Placeholders")."""

    __tablename__ = "text_presets"
    __table_args__ = (UniqueConstraint("user_id", "name"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    name: Mapped[str] = mapped_column(Unicode(64))
    # language or full locale ("de", "de_AT"); matched against the invoice
    # locale by language part, like the l10n catalog fallback chain
    language: Mapped[str] = mapped_column(Unicode(16))
    # {salutation: [org, mr, mrs], body: str, footer: str,
    #  valediction: str, signature: str} - all keys optional; missing ones
    # fall through to the l10n prose defaults
    strings: Mapped[dict] = mapped_column(JSON, default=dict)
    # reminder-flagged presets prefill payment reminders (Mahnungen)
    # instead of invoices: hidden from the invoice form's picker, offered
    # in the overdue dialog; the preset NAME doubles as the escalation
    # label printed on the letter
    reminder: Mapped[bool] = mapped_column(Boolean, default=False)
    # internal note about this preset: IMS-only (like invoices.comment /
    # clients.comment), never part of any document - deliberately a
    # column, not a strings key: strings holds DOCUMENT text
    comment: Mapped[str | None] = mapped_column(UnicodeText)
    date_created: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    user = relationship("User", back_populates="text_presets")
