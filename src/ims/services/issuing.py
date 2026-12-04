"""The invoice issuing pipeline.

gen1 spread this across the Invoice model, the marshmallow schemas
(escaping via serializer context) and the views (`prep_invoice`); side
effects like the accidental session-add of previews came from that
entanglement. Here the pipeline is explicit and works on detached objects:

    placeholders -> sequence -> number -> render (template plugin) -> final
"""

from babel.dates import format_date
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import select, update

from .. import l10n, refdata
from . import einvoice
from ..models import Client, Invoice, InvoiceItem, InvoiceSequence, Periodic, User
from ..models.user import utcnow
from ..plugins import INVOICE_TEMPLATES, NUMBER_GENERATORS, PluginError, is_available
from ..plugins.invoice_templates._context import _service_period

PLACEHOLDER_FIELDS = ("salutation", "body", "footer", "valediction", "payment_terms", "signature")

# bare placeholder names in display order - the SINGLE SOURCE the hint
# UIs render (exposed via /api/refdata); a test pins this list against
# the actual substitution dict, so a placeholder cannot exist without
# being advertised (or vice versa)
PROSE_PLACEHOLDERS = (
    "client_name", "client_name-first", "client_name-full",
    "user_name", "user_name-first", "user_name-full",
    "date_due", "amount_desc", "service_period",
    "buyer_reference", "order_reference",
)


def placeholder_values(invoice: Invoice, user: User, client: Client) -> dict:
    """::name:: -> substitution value for invoice prose."""
    return {
        "::client_name::": client.name or "",
        "::client_name-first::": client.name_first or "",
        "::client_name-full::": client.name_full or "",
        "::user_name::": user.name or "",
        "::user_name-first::": user.name_first or "",
        "::user_name-full::": user.name_full or "",
        # empty when the invoice deliberately states no due date; the
        # substitution runs AFTER the due-date resolution on purpose
        "::date_due::": format_date(
            invoice.date_due, format="medium", locale=user.locale_invoices or "en"
        ) if invoice.date_due else "",
        # the one-sum line name (empty on itemised invoices, where the
        # field does not exist); the default lump-sum body references it
        # so the printed prose and the e-invoice XML line name (BT-153)
        # coincide by construction - one entry, two outputs
        "::amount_desc::": invoice.amount_desc or "",
        # the same convenience string the templates print for the
        # service-period line: "Juni 2026", "2026", one date, or the
        # exact "start - end" range
        "::service_period::": _service_period(
            invoice.date_service_start,
            invoice.date_service_end,
            user.locale_invoices or "en",
        ),
        # e-invoice references (BT-10 / BT-13): resolved by issue() BEFORE
        # substitution; empty without e-invoicing (not stored then)
        "::buyer_reference::": invoice.buyer_reference or "",
        "::order_reference::": invoice.order_reference or "",
    }


def replace_placeholders(invoice: Invoice, user: User, client: Client) -> None:
    """Substitute ::client_name::-style placeholders in the text fields.
    Operates on the stored values on purpose (as gen1 did): the rendered
    document must never change retroactively because a name changed."""
    replacements = placeholder_values(invoice, user, client)
    for field in PLACEHOLDER_FIELDS:
        value = getattr(invoice, field)
        if not value:
            continue
        for key, repl in replacements.items():
            value = value.replace(key, repl)
        setattr(invoice, field, value)


class InvoiceValidationError(Exception):
    """The invoice violates a domain rule the user can fix; reported as a
    422 validation error against a specific field by the views."""

    def __init__(self, field: str, message: str):
        super().__init__(message)
        self.errors = {field: [message]}


class OutOfBusinessYearError(InvoiceValidationError):
    """date_issued falls outside the current business year."""

    def __init__(self, message: str):
        super().__init__("date_issued", message)


def _sequence_where(user: User, start: date):
    return (
        InvoiceSequence.user_id == user.id,
        InvoiceSequence.businessyear_start == start,
    )


def claim_next_seq(dbsession, user: User, start: date) -> int:
    """Atomically reserve the next sequence position for the business year
    beginning at `start` and return the number of invoices issued BEFORE
    it (the input number generators expect).

    The UPDATE takes the write lock, so concurrent issuers serialize here
    - before any number is computed - which prevents the same position
    from being used twice even for generators whose output differs per
    client. Because the claim lives in the same transaction as the
    invoice INSERT, a rollback (failed render, validation, crash) returns
    the position: no gaps in the numbering scheme.
    """
    result = dbsession.execute(
        update(InvoiceSequence)
        .where(*_sequence_where(user, start))
        .values(last_seq=InvoiceSequence.last_seq + 1)
    )
    if result.rowcount == 0:
        # first claim in this business year. Guaranteed to be position 1:
        # counter rows are never deleted, every issued invoice claims one,
        # date_issued is bounded to the claim window, and the anchor is
        # immutable once invoices exist - so a window without a row cannot
        # contain invoices. A concurrent first claim violates the primary
        # key and surfaces as IntegrityError (handled as 409 by the views).
        dbsession.add(
            InvoiceSequence(user_id=user.id, businessyear_start=start, last_seq=1)
        )
        dbsession.flush()
        return 0
    new_last = dbsession.execute(
        select(InvoiceSequence.last_seq).where(*_sequence_where(user, start))
    ).scalar_one()
    return new_last - 1


def peek_next_seq(dbsession, user: User, start: date) -> int:
    """Sequence input a preview would get - read-only, claims nothing."""
    last = dbsession.execute(
        select(InvoiceSequence.last_seq).where(*_sequence_where(user, start))
    ).scalar_one_or_none()
    return last if last is not None else 0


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
        "vat_id": getattr(party, "vat_id", None),
        "country": refdata.countries().get(party.country_id, {"id": party.country_id, "name": party.country_id}),
    }


def build_render_context(
    user: User,
    client: Client,
    invoice: Invoice,
    businessyear_start: date,
    tax_ids: list[dict] | None = None,
) -> dict:
    """A plain-data snapshot handed to template and number generator
    plugins, so they can never touch ORM objects or the session."""
    user_ctx = _party_context(user)
    user_ctx["currency"] = user.currency
    user_ctx["locale_invoices"] = user.locale_invoices
    user_ctx["tax_number"] = user.tax_number
    user_ctx["ku_id"] = user.ku_id
    user_ctx["email"] = user.email
    user_ctx["www"] = user.www
    user_ctx["phone"] = user.phone
    user_ctx["mobile"] = user.mobile
    user_ctx["bank_name"] = user.bank_name
    user_ctx["iban"] = user.iban
    user_ctx["bic"] = user.bic
    return {
        "invoice": {
            "draft": invoice.draft,
            # whether this render must produce the e-invoice container
            # (PDF/A-3): templates gate the pdfx baggage on it, so plain
            # invoices keep compiling without it. Previews follow the
            # setting too - what you preview is what will be issued.
            "einvoice": bool(user.einvoice),
            "number": invoice.number,
            # number generators derive their year prefix from this
            "businessyear_start": businessyear_start,
            "vat_treatment": invoice.vat_treatment or "standard",
            # structured issuer identifiers [{kind, value}]; the context
            # builder adds localized labels, templates decide placement
            # the resolved identifier list stays pipeline-internal; the
            # template contract is the two named slots below
            # treatment-INDEPENDENT issuer identifier for stable
            # letterhead/footer placement (single entry, never the
            # reverse-charge pair)
            "issuer_tax_id": issuer_identifier(
                user, invoice.vat_treatment or "standard"
            ),
            # counterparty identifier when the treatment mandates one
            # (reverse charge), else None - so placement-oriented
            # templates never index into tax_ids or sniff its length
            "customer_tax_id": next(
                (dict(e) for e in tax_ids or [] if e["kind"] == "customer_vat_id"),
                None,
            ),
            "date_issued": invoice.date_issued,
            "date_due": invoice.date_due,
            "date_service_start": invoice.date_service_start,
            "date_service_end": invoice.date_service_end,
            "amount": invoice.amount,
            "amount_gross": invoice.amount_gross,
            "vat_perc": invoice.vat_perc,
            "vat_abs": invoice.vat_abs,
            "no_vat": invoice.no_vat,
            "with_quantities": invoice.with_quantities,
            # frozen captions; None on cancellations by construction
            # (make_cancellation does not copy them - no item lines render)
            "item_headers": invoice.item_headers,
            "salutation": invoice.salutation,
            "body": invoice.body,
            "footer": invoice.footer,
            "valediction": invoice.valediction,
            "payment_terms": invoice.payment_terms,
            "signature": invoice.signature,
            "line_items": [
                {
                    "pos": item.pos,
                    "desc": item.desc,
                    # what the line sums to - templates print this next to
                    # the quantity ("23x desc ... 46,00"); the unit price
                    # is implied, not part of the render contract
                    "amount": item.line_total,
                    "quantity": item.quantity,
                    # UN/ECE Rec 20 code; templates MAY print it
                    "unit": item.unit,
                    "vat_perc": item.vat_perc,
                    "vat_abs": item.vat_abs,
                    "amount_gross": item.amount_gross,
                }
                for item in invoice.items
            ],
            "cancels": {
                "number": invoice.cancels.number,
                "date_issued": invoice.cancels.date_issued,
            } if invoice.cancels_id and invoice.cancels else None,
            "user": user_ctx,
            "client": _party_context(client),
        }
    }


def _check_vat_consistency(user: User, client: Client, invoice: Invoice) -> None:
    """The invoice's VAT treatment must fit the issuer, the recipient and
    the invoice data. Failing here (422, before a number is claimed) beats
    rendering an invoice that silently lacks a legally required element.
    Specification: VAT.md (single point of truth - update it with any
    change to these rules)."""
    treatment = refdata.VAT_TREATMENTS.get(invoice.vat_treatment or "standard")
    if treatment is None:
        raise InvoiceValidationError("vat_treatment", "Unknown VAT treatment")

    issuer_small = user.vats_id is None
    if treatment["issuer"] == "regular" and issuer_small:
        raise InvoiceValidationError(
            "vat_treatment",
            "This treatment requires a configured VAT scheme; your profile "
            "is set up as a small business (no VAT scheme)",
        )
    if treatment["issuer"] == "small_business" and not issuer_small:
        raise InvoiceValidationError(
            "vat_treatment",
            "The small business treatment is only available when no VAT "
            "scheme is configured in your profile",
        )

    rated_items = [item for item in invoice.items if item.vat_perc is not None]
    if treatment["with_vat"]:
        if invoice.items and len(rated_items) != len(invoice.items):
            raise InvoiceValidationError(
                "items",
                "Every item needs a VAT rate under this treatment; use a "
                "separate invoice for exempt supplies",
            )
        if not invoice.items and invoice.vat_perc is None:
            raise InvoiceValidationError(
                "vat_perc", "A VAT rate is required under this treatment"
            )
    else:
        if invoice.vat_perc is not None or rated_items:
            raise InvoiceValidationError(
                "vat_perc", "VAT rates must not be set under this treatment"
            )

    if treatment["requires_vat_ids"]:
        if not user.vat_id:
            raise InvoiceValidationError(
                "vat_treatment",
                "Your own VAT ID is required for this treatment - add it "
                "in the settings",
            )
        if not client.vat_id:
            raise InvoiceValidationError(
                "vat_treatment",
                "The client's VAT ID is required for this treatment - add "
                "it to the client",
            )


def resolve_tax_ids(user: User, client: Client, invoice: Invoice) -> list[dict]:
    """Exactly one issuer tax identifier appears on an invoice
    (§ 14 Abs. 4 Nr. 2 UStG: Steuernummer OR USt-IdNr; § 34a UStDV adds
    the Kleinunternehmer-IdNr for small-business invoices). Resolution:

    - reverse charge: no choice - § 14a demands specifically the USt-IdNr
      of BOTH parties (their presence is checked in _check_vat_consistency)
    - otherwise: vat_id, then ku_id (lawful only under the small-business
      treatment), then tax_number

    Returns structured entries [{kind, value}] - templates decide the
    formatting and placement; labels are attached per locale in the
    render-context builder."""
    treatment = refdata.VAT_TREATMENTS[invoice.vat_treatment or "standard"]
    if treatment["requires_vat_ids"]:
        return [
            {"kind": "issuer_vat_id", "value": user.vat_id},
            {"kind": "customer_vat_id", "value": client.vat_id},
        ]
    return [issuer_identifier(user, treatment["id"])]


def issuer_identifier(user: User, treatment_id: str = "standard") -> dict:
    """The issuer's OWN identifier (vat_id > ku_id > tax_number),
    independent of what a treatment additionally mandates. Rendered as
    `invoice.issuer_tax_id` so templates can keep a treatment-independent
    letterhead/footer line; `invoice.tax_ids` remains the mandatory set."""
    if user.vat_id:
        return {"kind": "vat_id", "value": user.vat_id}
    if user.ku_id and treatment_id == "small_business":
        return {"kind": "ku_id", "value": user.ku_id}
    if user.tax_number:
        return {"kind": "tax_number", "value": user.tax_number}
    # e.g. only a KU-IdNr configured, but a treatment it is not valid for
    raise InvoiceValidationError(
        "vat_treatment",
        "No usable tax identifier for this treatment: it requires your "
        "Steuernummer or VAT ID (a Kleinunternehmer-IdNr is only valid on "
        "small-business invoices)",
    )


def _check_einvoice_requirements(template, invoice: Invoice, user: User, client: Client) -> None:
    """E-invoices (user.einvoice on) need data plain invoices do not -
    the XRechnung CIUS mandates it (BR-DE rules; see VAT.md). Checked
    BEFORE the number claim like everything else; the invoice is
    refused, never issued incompletely. Runs for previews too, so the
    form learns about gaps before a real issue."""
    if not getattr(template, "features", {}).get("pdfa3"):
        raise InvoiceValidationError(
            "template_id",
            f"Template {template.name!r} cannot produce e-invoices "
            "(no PDF/A-3 output) - pick one that can, or disable "
            "e-invoicing in the settings",
        )
    if not client.email:
        raise InvoiceValidationError(
            "client_id",
            "client does not fulfil the e-invoice requirements: "
            "e-mail address missing",
        )
    # BT-10 is mandatory in XRechnung (BR-DE-15); resolved by issue()
    # from the invoice's value or the client's default
    if not invoice.buyer_reference:
        raise InvoiceValidationError(
            "buyer_reference",
            "e-invoices need a buyer reference - enter it on the invoice "
            "or as the client's default",
        )
    # Seller data (phone/mobile, IBAN) is guaranteed present by UserSchema:
    # user.einvoice cannot be saved on without it (see
    # schemas.user.check_einvoice_requirements), so no re-check here.
    if not invoice.items and not invoice.amount_desc:
        raise InvoiceValidationError(
            "amount_desc",
            "e-invoices need at least one named line - provide the line "
            "description for the amount",
        )
    # BR-CO-25: a positive amount due needs a due date or payment terms
    if (not invoice.cancels_id and invoice.date_due is None
            and not invoice.payment_terms):
        raise InvoiceValidationError(
            "payment_terms",
            "e-invoices without a due date must state payment terms",
        )


def _check_template_capabilities(template, invoice: Invoice, user: User) -> None:
    """Templates declare what they can render (features); an invoice that
    needs more must be rejected, never rendered incompletely."""
    features = getattr(template, "features", {}) or {}
    # a template with fixed wording declares its document languages;
    # rendering it for another invoice locale would produce a
    # mixed-language document
    languages = features.get("languages")
    if languages:
        language = (user.locale_invoices or "en").replace("-", "_").split("_")[0]
        if language not in languages:
            raise InvoiceValidationError(
                "template_id",
                f"Template {template.name!r} only renders documents in: "
                + ", ".join(languages),
            )
    treatment = invoice.vat_treatment or "standard"
    if treatment not in features.get("vat_treatments", ()):
        raise InvoiceValidationError(
            "template_id",
            f"Template {template.name!r} does not support the "
            f"{treatment!r} VAT treatment",
        )
    if invoice.items and not features.get("items"):
        raise InvoiceValidationError(
            "template_id", f"Template {template.name!r} does not support items"
        )
    rates = {item.vat_perc for item in invoice.items if item.vat_perc is not None}
    if len(rates) > 1 and not features.get("vat_breakdown_multi_rate"):
        raise InvoiceValidationError(
            "template_id",
            f"Template {template.name!r} cannot render a breakdown of "
            "multiple VAT rates on one invoice",
        )


def issue(
    dbsession,
    user: User,
    client: Client,
    invoice: Invoice,
    with_due_date: bool | None = None,
) -> None:
    """Assign an invoice number and render the final document.

    The invoice is NOT added to the session here; previews stay transient.
    `invoice.draft` decides whether templates render a draft watermark.
    `with_due_date` is the caller's tri-state due-date decision: True
    forces one (explicit or computed), False forbids one, None falls back
    to the user's default_due_notice setting.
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

    _check_vat_consistency(user, client, invoice)
    _check_template_capabilities(template, invoice, user)
    tax_ids = resolve_tax_ids(user, client, invoice)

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

    # Zahlungsziel: resolve the due date. Cancellations never state one
    # (nothing to pay). Otherwise the caller's tri-state decision applies,
    # falling back to the user's default_due_notice setting; with a due
    # date wanted, an explicit date wins over date_issued + default days.
    # Templates render the notice only when a due date exists.
    if invoice.cancels_id:
        invoice.date_due = None
    else:
        include = with_due_date
        if include is None:
            include = user.default_due_notice if user.default_due_notice is not None else True
        if not include:
            if invoice.date_due is not None:
                raise InvoiceValidationError(
                    "date_due",
                    "A due date was supplied although the invoice is to be "
                    "issued without one",
                )
        elif invoice.date_due is None:
            days = user.default_payment_days if user.default_payment_days is not None else 14
            invoice.date_due = when + timedelta(days=days)
        elif invoice.date_due < when:
            raise InvoiceValidationError(
                "date_due", "The due date cannot lie before the date of invoice"
            )

    # when to start offering payment reminders: the printed due date, or
    # - without one - issue + 30 days: payment is due immediately
    # (§ 271 Abs. 1 BGB) and default begins at the latest 30 days after
    # due date and receipt of the invoice (§ 286 Abs. 3 BGB; consumers
    # only if the invoice said so), which issue + 30 approximates - a
    # courtesy threshold, not a legal requirement. Cancellations
    # chase nothing. NULL from here on means "muted by the user".
    if invoice.cancels_id:
        invoice.remind_after = None
    else:
        invoice.remind_after = invoice.date_due or (when + timedelta(days=30))

    if invoice.payment_terms is None and invoice.cancels_id is None:
        # None = never set (API callers, periodics) -> baseline wording.
        # EMPTY STRING = deliberately deselected in the form -> no line.
        # Cancellations stay silent: they never request payment.
        key = (
            "prose_default.payment_terms"
            if invoice.date_due is not None
            else "prose_default.payment_terms_no_due"
        )
        invoice.payment_terms = l10n.document_string(
            key, user.locale_invoices or "en"
        )
    # e-invoice references: the invoice's own buyer reference, else the
    # client's default - frozen on the invoice from here on. Without
    # e-invoicing they are not part of the document, so none is stored.
    # Resolved BEFORE the substitution: ::buyer_reference:: must see an
    # inherited client default too.
    if user.einvoice:
        invoice.buyer_reference = (
            (invoice.buyer_reference or "").strip()
            or (client.buyer_reference or "").strip() or None
        )
        invoice.order_reference = (invoice.order_reference or "").strip() or None
    else:
        invoice.buyer_reference = None
        invoice.order_reference = None
    replace_placeholders(invoice, user, client)
    if user.einvoice:
        _check_einvoice_requirements(template, invoice, user, client)
    if invoice.items:
        # items are authoritative for the net amount (line totals: with a
        # quantity, item.amount is the unit price)
        invoice.amount = sum((i.line_total for i in invoice.items), Decimal(0))

    # previews must not consume a number; real issuance claims one
    # atomically (and gives it back via rollback if anything below fails)
    if invoice.draft:
        seq = peek_next_seq(dbsession, user, start)
    else:
        seq = claim_next_seq(dbsession, user, start)
        # remember WHICH position this invoice holds: deletion may only
        # release the highest claimed position (see Invoice.seq_position)
        invoice.seq_position = seq + 1
        # the INVOICE is born now; a consumed draft's creation time is the
        # draft's biography, not the invoice's
        invoice.date_created = utcnow()
    context = build_render_context(user, client, invoice, start, tax_ids)
    invoice.number = generator.gen_nr(seq, context)
    invoice.nr_generator_id = generator.id
    context["invoice"]["number"] = invoice.number

    invoice.intermediate, invoice.final = template.render(context)

    # e-invoice (ZUGFeRD XRECHNUNG profile): the XML mirrors the stored
    # invoice; the hybrid replaces `final`, the bare XML is kept for
    # B2G portals / audits. Previews stay visual-only.
    if user.einvoice and not invoice.draft:
        xml = einvoice.build_xml(user, client, invoice)
        invoice.final = einvoice.embed_xml(invoice.final, xml)
        invoice.einvoice = xml


def make_cancellation(invoice: Invoice) -> Invoice:
    """Build the cancellation counterpart of an issued invoice: same
    contents, negated amounts, issued now."""
    cancellation = Invoice(
        user_id=invoice.user_id,
        client_id=invoice.client_id,
        template_id=invoice.template_id,
        amount=-invoice.amount if invoice.amount is not None else None,
        # the e-invoice's synthetic line (one-sum invoices) names the
        # same supply on the cancellation
        amount_desc=invoice.amount_desc,
        # routed like the original (the office that booked it); the
        # cancellation form may override - e.g. the recipient asks for
        # the correcting office
        buyer_reference=invoice.buyer_reference,
        order_reference=invoice.order_reference,
        vat_perc=invoice.vat_perc,
        vat_treatment=invoice.vat_treatment,
        # prose deliberately NOT copied (decisions 2026-07-08): the
        # reference to the original imports its supply description
        # (§ 31 Abs. 5 UStDV), the copied payment-requesting footer was
        # misleading, and salutation/valediction read oddly on a purely
        # informative document - the cancellation is a terse counterpart
        signature=invoice.signature,
        date_issued=utcnow(),
        date_due=None,  # nothing to pay on a cancellation
        date_service_start=invoice.date_service_start,
        date_service_end=invoice.date_service_end,
        draft=False,
        cancels_id=invoice.id,
        items=[
            InvoiceItem(
                pos=item.pos,
                desc=item.desc,
                # negate the unit price, keep the quantity: HALF_EVEN
                # rounding is symmetric, so the line totals negate exactly
                amount=-item.amount,
                quantity=item.quantity,
                unit=item.unit,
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
        vat_treatment=template_invoice.vat_treatment,
        salutation=template_invoice.salutation,
        body=template_invoice.body,
        footer=template_invoice.footer,
        valediction=template_invoice.valediction,
        payment_terms=template_invoice.payment_terms,
        signature=template_invoice.signature,
        # NULL buyer reference on the template = the client's default at
        # each run (a changed Leitweg-ID reaches every later invoice)
        buyer_reference=template_invoice.buyer_reference,
        order_reference=template_invoice.order_reference,
        date_issued=utcnow(),
        date_service_start=periodic.date_service_start,
        date_service_end=periodic.date_service_end,
        draft=False,
    )
