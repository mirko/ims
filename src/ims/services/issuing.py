"""The invoice issuing pipeline.

gen1 spread this across the Invoice model, the marshmallow schemas
(escaping via serializer context) and the views (`prep_invoice`); side
effects like the accidental session-add of previews came from that
entanglement. Here the pipeline is explicit and works on detached objects:

    placeholders -> sequence -> number -> render (template plugin) -> final
"""

from datetime import date, datetime, time
from decimal import Decimal

from sqlalchemy import func, select, update

from .. import refdata
from ..models import Client, Invoice, InvoiceItem, InvoiceSequence, Periodic, User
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


class OutOfBusinessYearError(Exception):
    """date_issued falls outside the current business year (reported as a
    422 validation error by the views)."""


def _issued_count_in_window(dbsession, user: User, start: date) -> int:
    """Issued invoices within one business year - only used to initialise
    the counter row lazily (see InvoiceSequence). The window bounds come
    from the user's anchored anniversaries, the same arithmetic that keys
    the counter rows - the two must never disagree."""
    lo = datetime.combine(start, time.min)
    hi = datetime.combine(user.businessyear_start_after(start), time.min)
    stmt = (
        select(func.count())
        .select_from(Invoice)
        .where(
            Invoice.user_id == user.id,
            Invoice.draft.is_(False),
            Invoice.number.is_not(None),
            Invoice.date_issued >= lo,
            Invoice.date_issued < hi,
        )
    )
    return dbsession.execute(stmt).scalar_one()


def _sequence_where(user: User, start: date):
    return (
        InvoiceSequence.user_id == user.id,
        InvoiceSequence.businessyear_start == start,
    )


def claim_next_seq(dbsession, user: User) -> int:
    """Atomically reserve the next sequence position for this user's
    current business year and return the number of invoices issued BEFORE
    it (the input number generators expect).

    The UPDATE takes the write lock, so concurrent issuers serialize here
    - before any number is computed - which prevents the same position
    from being used twice even for generators whose output differs per
    client. Because the claim lives in the same transaction as the
    invoice INSERT, a rollback (failed render, validation, crash) returns
    the position: no gaps in the numbering scheme.
    """
    start = user.date_current_businessyear_start
    result = dbsession.execute(
        update(InvoiceSequence)
        .where(*_sequence_where(user, start))
        .values(last_seq=InvoiceSequence.last_seq + 1)
    )
    if result.rowcount == 0:
        # first claim in this business year: initialise from the invoices
        # already present, so pre-counter databases continue seamlessly.
        # A concurrent first claim violates the primary key and surfaces
        # as IntegrityError (handled as 409 by the views).
        seq = _issued_count_in_window(dbsession, user, start) + 1
        dbsession.add(
            InvoiceSequence(user_id=user.id, businessyear_start=start, last_seq=seq)
        )
        dbsession.flush()
        return seq - 1
    new_last = dbsession.execute(
        select(InvoiceSequence.last_seq).where(*_sequence_where(user, start))
    ).scalar_one()
    return new_last - 1


def peek_next_seq(dbsession, user: User) -> int:
    """Sequence input a preview would get - read-only, claims nothing."""
    start = user.date_current_businessyear_start
    last = dbsession.execute(
        select(InvoiceSequence.last_seq).where(*_sequence_where(user, start))
    ).scalar_one_or_none()
    if last is None:
        last = _issued_count_in_window(dbsession, user, start)
    return last


def release_last_seq(dbsession, user: User, invoice: Invoice) -> None:
    """Return the position of a deleted invoice to the counter. Only ever
    called for the most recently issued invoice (the delete rule), so a
    plain decrement is correct and the number will be reused - no gap."""
    when = invoice.date_issued.date() if invoice.date_issued else date.today()
    start = user.businessyear_start_for(when)
    if start is None:
        return
    dbsession.execute(
        update(InvoiceSequence)
        .where(*_sequence_where(user, start), InvoiceSequence.last_seq > 0)
        .values(last_seq=InvoiceSequence.last_seq - 1)
    )


def claim_periodic_run(dbsession, periodic: Periodic) -> bool:
    """Optimistically claim the next run of a periodic: increment
    times_issued only if it still has the value we based the invoice on.
    Returns False if a concurrent request got there first (the classic
    lost-update race, which would bill the same period twice)."""
    expected = periodic.times_issued
    result = dbsession.execute(
        update(Periodic)
        .where(Periodic.id == periodic.id, Periodic.times_issued == expected)
        .values(times_issued=expected + 1)
    )
    if result.rowcount != 1:
        return False
    dbsession.expire(periodic, ["times_issued"])
    return True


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

    # date_issued must fall inside the current business year. gen1 decided
    # (and documented in models.py) that issuing for a previous business
    # year is denied; the upper bound is new and protects the counter: an
    # invoice dated into another year would be claimed against the current
    # counter row but counted into a different window on a later lazy
    # initialisation - a duplicate-number risk. The lower bound also caps
    # at the anchor itself, so a business year configured to start in the
    # future does not open a phantom previous year.
    start = user.date_current_businessyear_start
    lo = max(start, user.date_businessyear_start)
    hi = user.businessyear_start_after(start)
    when = invoice.date_issued.date() if invoice.date_issued else None
    if when is None or not (lo <= when < hi):
        raise OutOfBusinessYearError(
            f"date_issued must fall within the current business year "
            f"({lo} up to, not including, {hi})"
        )

    replace_placeholders(invoice, user, client)
    if invoice.items:
        # items are authoritative for the net amount
        invoice.amount = sum((i.amount for i in invoice.items), Decimal(0))

    # previews must not consume a number; real issuance claims one
    # atomically (and gives it back via rollback if anything below fails)
    if invoice.draft:
        seq = peek_next_seq(dbsession, user)
    else:
        seq = claim_next_seq(dbsession, user)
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
