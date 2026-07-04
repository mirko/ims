"""The invoice issuing pipeline.

gen1 spread this across the Invoice model, the marshmallow schemas
(escaping via serializer context) and the views (`prep_invoice`); side
effects like the accidental session-add of previews came from that
entanglement. Here the pipeline is explicit and works on detached objects:

    placeholders -> sequence -> number -> render (template plugin) -> final
"""

from datetime import datetime, time
from decimal import Decimal

from sqlalchemy import func, select

from .. import refdata
from ..models import Client, Invoice, InvoiceItem, User
from ..models.user import utcnow
from ..plugins import INVOICE_TEMPLATES, NUMBER_GENERATORS, PluginError, is_available

PLACEHOLDER_FIELDS = ("salutation", "body", "footer", "valediction", "signature")


def replace_placeholders(invoice: Invoice, user: User, client: Client) -> None:
    """Substitute ::client_name::-style placeholders in the text fields.
    Operates on the stored values on purpose (as gen1 did): the rendered
    document must never change retroactively because a name changed."""
    replacements = {
        "::client_name::": client.name or "",
        "::client_name-first::": client.name_first or "",
        "::client_name-full::": client.name_full or "",
        "::user_name::": user.name or "",
        "::user_name-first::": user.name_first or "",
        "::user_name-full::": user.name_full or "",
    }
    for field in PLACEHOLDER_FIELDS:
        value = getattr(invoice, field)
        if not value:
            continue
        for key, repl in replacements.items():
            value = value.replace(key, repl)
        setattr(invoice, field, value)


def issued_count_in_business_year(dbsession, user: User) -> int:
    """Number of issued invoices in the user's current business year; the
    sequence input for number generators."""
    start = user.date_current_businessyear_start
    stmt = (
        select(func.count())
        .select_from(Invoice)
        .where(
            Invoice.user_id == user.id,
            Invoice.draft.is_(False),
            Invoice.number.is_not(None),
            Invoice.date_issued >= datetime.combine(start, time.min),
        )
    )
    return dbsession.execute(stmt).scalar_one()


def _party_context(party) -> dict:
    return {
        "name": party.name,
        "name_first": party.name_first,
        "name_full": party.name_full,
        "entity": party.entity,
        "street": party.street,
        "house_nr": party.house_nr,
        "zip_code": party.zip_code,
        "city": party.city,
        "country": refdata.countries().get(party.country_id, {"id": party.country_id, "name": party.country_id}),
    }


def build_render_context(user: User, client: Client, invoice: Invoice) -> dict:
    """A plain-data snapshot handed to template and number generator
    plugins, so they can never touch ORM objects or the session."""
    user_ctx = _party_context(user)
    user_ctx["currency"] = user.currency
    user_ctx["locale_invoices"] = user.locale_invoices
    return {
        "invoice": {
            "draft": invoice.draft,
            "number": invoice.number,
            "date_issued": invoice.date_issued,
            "date_service_start": invoice.date_service_start,
            "date_service_end": invoice.date_service_end,
            "amount": invoice.amount,
            "amount_gross": invoice.amount_gross,
            "vat_perc": invoice.vat_perc,
            "vat_abs": invoice.vat_abs,
            "no_vat": invoice.no_vat,
            "salutation": invoice.salutation,
            "body": invoice.body,
            "footer": invoice.footer,
            "valediction": invoice.valediction,
            "signature": invoice.signature,
            "line_items": [
                {
                    "pos": item.pos,
                    "desc": item.desc,
                    "amount": item.amount,
                    "vat_perc": item.vat_perc,
                    "vat_abs": item.vat_abs,
                    "amount_gross": item.amount_gross,
                }
                for item in invoice.items
            ],
            "cancels": {"number": invoice.cancels.number} if invoice.cancels_id and invoice.cancels else None,
            "user": user_ctx,
            "client": _party_context(client),
        }
    }


def issue(dbsession, user: User, client: Client, invoice: Invoice) -> None:
    """Assign an invoice number and render the final document.

    The invoice is NOT added to the session here; previews stay transient.
    `invoice.draft` decides whether templates render a draft watermark.
    """
    if not user.set_up:
        raise PluginError("User profile is not fully configured yet")
    # defence in depth: the API views check availability too, but stored
    # references (periodics, user settings) may point at plugins that were
    # restricted after the fact
    template = INVOICE_TEMPLATES.get(invoice.template_id)
    if template is None or not is_available(template, user):
        raise PluginError(
            f"Invoice template {invoice.template_id!r} is unknown or not "
            "available to this user"
        )
    generator = NUMBER_GENERATORS.get(user.invoice_nr_generator_id)
    if generator is None or not is_available(generator, user):
        raise PluginError("No usable invoice number generator configured")

    replace_placeholders(invoice, user, client)
    if invoice.items:
        # items are authoritative for the net amount
        invoice.amount = sum((i.amount for i in invoice.items), Decimal(0))

    seq = issued_count_in_business_year(dbsession, user)
    context = build_render_context(user, client, invoice)
    invoice.number = generator.gen_nr(seq, context)
    invoice.nr_generator_id = generator.id
    context["invoice"]["number"] = invoice.number

    invoice.code, invoice.final = template.render(context)


def make_cancellation(invoice: Invoice) -> Invoice:
    """Build the cancellation counterpart of an issued invoice: same
    contents, negated amounts, issued now."""
    cancellation = Invoice(
        user_id=invoice.user_id,
        client_id=invoice.client_id,
        template_id=invoice.template_id,
        amount=-invoice.amount if invoice.amount is not None else None,
        vat_perc=invoice.vat_perc,
        salutation=invoice.salutation,
        body=invoice.body,
        footer=invoice.footer,
        valediction=invoice.valediction,
        signature=invoice.signature,
        date_issued=utcnow(),
        date_service_start=invoice.date_service_start,
        date_service_end=invoice.date_service_end,
        draft=False,
        cancels_id=invoice.id,
        items=[
            InvoiceItem(
                pos=item.pos,
                desc=item.desc,
                amount=-item.amount,
                vat_perc=item.vat_perc,
            )
            for item in invoice.items
        ],
    )
    return cancellation


def make_from_periodic(periodic) -> Invoice:
    """Build the next invoice of a recurring series. The service period is
    derived from the periodic's schedule (gen1 copied the template's static
    dates instead, so every issued invoice claimed the same period)."""
    template_invoice = periodic.template
    return Invoice(
        user_id=periodic.user_id,
        client_id=template_invoice.client_id,
        template_id=template_invoice.template_id,
        amount=template_invoice.amount,
        vat_perc=template_invoice.vat_perc,
        salutation=template_invoice.salutation,
        body=template_invoice.body,
        footer=template_invoice.footer,
        valediction=template_invoice.valediction,
        signature=template_invoice.signature,
        date_issued=utcnow(),
        date_service_start=periodic.date_service_start,
        date_service_end=periodic.date_service_end,
        draft=False,
    )
