"""Payment reminders (Zahlungserinnerung / Mahnung).

A notice chases exactly the original invoice's open amount - no default
interest, no damages (decision 2026-07-11). It never touches the invoice
numbering or VAT pipelines: legally a Mahnung is form-free (§ 286 BGB)
and creates default by itself; the NAME (from a reminder-flagged text
preset) is the only escalation notion. Prose flows through rendering and
survives only inside the frozen PDF."""

from datetime import date, timedelta

from babel import Locale
from babel.dates import format_date
from babel.numbers import format_decimal

from .. import l10n
from ..models import Client, Invoice, PaymentNotice, User
from ..plugins import PluginError

# how far the offer retreats after a notice was created (UI constant,
# adjustable per snooze anyway)
SNOOZE_AFTER_NOTICE_DAYS = 7

PROSE_FIELDS = ("salutation", "body", "valediction", "signature")


def _substitute(value: str, replacements: dict) -> str:
    for key, repl in replacements.items():
        value = value.replace(key, repl)
    return value


def build_notice_context(
    user: User, client: Client, invoice: Invoice, *,
    name: str, date_deadline: date | None, prose: dict,
) -> dict:
    """Plain-data context for the reminder letter, mirroring the invoice
    render contract's shape under `notice.` - parties, labels, the frame
    line referencing the chased invoice, and the substituted prose."""
    from .issuing import _party_context  # shared party snapshot

    loc = Locale.parse(user.locale_invoices or "en")
    replacements = {
        "::invoice_number::": invoice.number or "",
        "::invoice_date::": format_date(
            invoice.date_issued.date() if invoice.date_issued else date.today(),
            format="medium", locale=loc,
        ),
        "::amount_due::": (
            format_decimal(invoice.amount_gross, format="#,##0.00", locale=loc)
            + " " + (user.currency or "")
        ).strip(),
        "::date_deadline::": format_date(date_deadline, format="medium", locale=loc)
        if date_deadline else "",
        "::date_due::": format_date(invoice.date_due, format="medium", locale=loc)
        if invoice.date_due else "",
        # notices created BEFORE this one (the context is built before
        # the new notice row exists): "bereits ::reminder_count:: Mal
        # erinnert" / "this is reminder number N+1"
        "::reminder_count::": str(invoice.notice_count),
        # ...and the ordinal of the one being written (count + 1):
        # "dies ist unsere ::reminder_ordinal::. Mahnung"
        "::reminder_ordinal::": str(invoice.notice_count + 1),
        "::client_name::": client.name or "",
        "::client_name-first::": client.name_first or "",
        "::client_name-full::": client.name_full or "",
        "::user_name::": user.name or "",
        "::user_name-first::": user.name_first or "",
        "::user_name-full::": user.name_full or "",
    }

    def default(field):
        if field == "body":
            body = l10n.document_string("prose_default.reminder_body", loc)
            tail_key = (
                "prose_default.reminder_deadline"
                if date_deadline else "prose_default.reminder_no_deadline"
            )
            return f"{body} {l10n.document_string(tail_key, loc)}"
        return l10n.document_string(f"prose_default.{field}", loc) or ""

    resolved = {}
    for field in PROSE_FIELDS:
        value = prose.get(field)
        if value is None:
            value = default(field)
        if isinstance(value, list):  # gendered variant lists
            value = value[client.entity] if client.entity < len(value) and value[client.entity] else value[0]
        resolved[field] = _substitute(value or "", replacements)

    user_ctx = _party_context(user)
    user_ctx.update(
        email=user.email, www=user.www, phone=user.phone, mobile=user.mobile,
        bank_name=user.bank_name, iban=user.iban, bic=user.bic,
        currency=user.currency, locale_invoices=user.locale_invoices,
    )
    return {
        "notice": {
            # the name substitutes like prose (the catalog default carries
            # ::reminder_ordinal::); the SUBSTITUTED form is also what gets
            # stored - history and badges must show "Zahlungserinnerung
            # (2)", never a raw marker
            "name": _substitute(name, replacements),
            "re_line": l10n.document_string("doc_label.reminder_re", loc).format(
                number=invoice.number,
                date=replacements["::invoice_date::"],
            ),
            "date_created": format_date(date.today(), format="d. MMMM y", locale=loc),
            "date_deadline": replacements["::date_deadline::"],
            "labels": {
                key: l10n.document_string(f"doc_label.{key}", loc)
                for key in ("date", "bank", "iban", "bic")
            },
            "user": user_ctx,
            "client": _party_context(client),
            **resolved,
        }
    }


def create_notice(
    dbsession, user: User, client: Client, invoice: Invoice, *,
    name: str, date_deadline: date | None, prose: dict,
) -> PaymentNotice:
    template = invoice.template
    if template is None or not getattr(template, "features", {}).get("reminders"):
        raise PluginError(
            "The invoice's template does not support payment reminders"
        )
    ctx = build_notice_context(
        user, client, invoice,
        name=name, date_deadline=date_deadline, prose=prose,
    )
    _, final = template.render_reminder(ctx)
    notice = PaymentNotice(
        user_id=user.id,
        invoice_id=invoice.id,
        name=ctx["notice"]["name"],
        template_id=template.id,
        date_deadline=date_deadline,
        final=final,
    )
    dbsession.add(notice)
    # retreat the offer so it does not nag daily right after a notice
    invoice.remind_after = date.today() + timedelta(days=SNOOZE_AFTER_NOTICE_DAYS)
    dbsession.flush()
    return notice
