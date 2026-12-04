"""Payment reminders (Zahlungserinnerung / Mahnung).

A notice chases exactly the original invoice's open amount - no default
interest, no damages (decision 2026-07-11). It never touches the invoice
numbering or VAT pipelines: legally a Mahnung is form-free (§ 286 BGB)
and creates default by itself; the NAME (prefilled from a reminder
preset's subject string) is the only escalation notion. Prose flows
through rendering and survives only inside the frozen PDF."""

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


# bare names in display order - single source for the reminder hint UIs
# (via /api/refdata), pinned against placeholder_values by a test
REMINDER_PLACEHOLDERS = (
    "invoice_number", "invoice_date", "amount_due", "amount_net",
    "amount_gross", "date_due", "service_period",
    "reminder_count", "reminder_ordinal",
    "client_name", "client_name-first", "client_name-full",
    "user_name", "user_name-first", "user_name-full",
    "buyer_reference", "order_reference",
)


def placeholder_values(
    user: User, client: Client, invoice: Invoice,
    prior_count: int | None, loc,
) -> dict:
    """::name:: -> substitution value for reminder prose."""
    from ..plugins.invoice_templates._context import _service_period

    def money(value):
        return (
            format_decimal(value, format="#,##0.00", locale=loc)
            + " " + (user.currency or "")
        ).strip()

    return {
        "::invoice_number::": invoice.number or "",
        "::invoice_date::": format_date(
            invoice.date_issued.date() if invoice.date_issued else date.today(),
            format="medium", locale=loc,
        ),
        # what is owed (currently always the full gross - partial
        # payments are not modelled) ...
        "::amount_due::": money(invoice.amount_gross),
        # ... and the invoiced amounts as historical facts
        "::amount_net::": money(invoice.amount),
        "::amount_gross::": money(invoice.amount_gross),
        "::date_due::": format_date(invoice.date_due, format="medium", locale=loc)
        if invoice.date_due else "",
        # notices created BEFORE this one: for a NEW notice that is all
        # existing rows (the context is built before the new row exists);
        # for a re-authored one, its position in the history
        "::reminder_count::": str(
            invoice.notice_count if prior_count is None else prior_count
        ),
        # ...and the ordinal of the one being written (count + 1)
        "::reminder_ordinal::": str(
            (invoice.notice_count if prior_count is None else prior_count) + 1
        ),
        "::client_name::": client.name or "",
        "::client_name-first::": client.name_first or "",
        "::client_name-full::": client.name_full or "",
        "::user_name::": user.name or "",
        "::user_name-first::": user.name_first or "",
        "::user_name-full::": user.name_full or "",
        # the chased invoice's service period - the same convenience
        # string the documents print (whole months/years named)
        "::service_period::": _service_period(
            invoice.date_service_start, invoice.date_service_end, loc
        ) if invoice.date_service_start and invoice.date_service_end else "",
        # the chased invoice's frozen e-invoice references (BT-10 / BT-13);
        # empty for invoices issued without e-invoicing
        "::buyer_reference::": invoice.buyer_reference or "",
        "::order_reference::": invoice.order_reference or "",
    }


def build_notice_context(
    user: User, client: Client, invoice: Invoice, *,
    name: str, prose: dict,
    prior_count: int | None = None, print_date: date | None = None,
) -> dict:
    """Plain-data context for the reminder letter, mirroring the invoice
    render contract's shape under `notice.` - parties, labels, the frame
    line referencing the chased invoice, and the substituted prose."""
    from .issuing import _party_context  # shared party snapshot

    loc = Locale.parse(user.locale_invoices or "en")
    replacements = placeholder_values(user, client, invoice, prior_count, loc)

    def default(field):
        if field == "body":
            # without a due date there is none to name: the variant says
            # "open since the invoice date" instead of printing an empty
            # "due on" (same split as payment_terms / payment_terms_no_due)
            key = ("prose_default.reminder_body" if invoice.date_due
                   else "prose_default.reminder_body_no_due")
            return l10n.document_string(key, loc)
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
            # re-authored notices keep their ORIGINAL letter date - a typo
            # fix must not redate the document
            "date_created": format_date(
                print_date or date.today(), format="dd.MM.y", locale=loc
            ),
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
    name: str, prose: dict,
) -> PaymentNotice:
    template = invoice.template
    if template is None or not getattr(template, "features", {}).get("reminders"):
        raise PluginError(
            "The invoice's template does not support payment reminders"
        )
    ctx = build_notice_context(user, client, invoice, name=name, prose=prose)
    _, final = template.render_reminder(ctx)
    notice = PaymentNotice(
        user_id=user.id,
        invoice_id=invoice.id,
        name=ctx["notice"]["name"],
        template_id=template.id,
        final=final,
    )
    dbsession.add(notice)
    # retreat the offer so it does not nag daily right after a notice
    invoice.remind_after = date.today() + timedelta(days=SNOOZE_AFTER_NOTICE_DAYS)
    dbsession.flush()
    return notice


def recompute_remind_after(invoice: Invoice) -> None:
    """Rewind the offer schedule after a notice deletion: back to the
    latest remaining notice's retreat (its creation + the snooze days),
    or - with no notices left - to the pristine initialization (due date,
    else issue + 30; as if no reminder was ever issued). An explicit mute
    (NULL) is a user decision and stays untouched."""
    if invoice.remind_after is None:
        return
    if invoice.payment_notices:
        latest = max(n.date_created for n in invoice.payment_notices)
        invoice.remind_after = latest.date() + timedelta(days=SNOOZE_AFTER_NOTICE_DAYS)
    else:
        invoice.remind_after = invoice.date_due or (
            invoice.date_issued.date() + timedelta(days=30)
        )


def update_notice(
    dbsession, user: User, client: Client, notice: PaymentNotice, *,
    name: str, prose: dict,
) -> PaymentNotice:
    """Re-author an existing notice: same row, same position in history,
    same letter date - only name and freshly rendered document change
    (the previous text is not recoverable; notices store no prose)."""
    invoice = notice.invoice
    template = invoice.template
    if template is None or not getattr(template, "features", {}).get("reminders"):
        raise PluginError(
            "The invoice's template does not support payment reminders"
        )
    ctx = build_notice_context(
        user, client, invoice, name=name, prose=prose,
        prior_count=invoice.payment_notices.index(notice),
        print_date=notice.date_created.date(),
    )
    _, final = template.render_reminder(ctx)
    notice.name = ctx["notice"]["name"]
    notice.final = final
    # deliberately NOT touching invoice.remind_after: re-authoring fixes
    # a document, it is not a new dunning step
    dbsession.flush()
    return notice
