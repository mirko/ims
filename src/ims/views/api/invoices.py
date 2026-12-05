from datetime import date, datetime, time

from marshmallow import ValidationError
from pyramid.view import view_config
from sqlalchemy import extract, func, or_, select
from sqlalchemy.exc import IntegrityError

from ...models import Client, Invoice, InvoiceItem, Periodic
from ...plugins import INVOICE_TEMPLATES, PluginError, is_available
from ...schemas import InvoiceSchema
from ...schemas.invoice import INVOICE_WRITABLE
from ...services import email as email_service
from ...services import issuing, reminders
from . import json_error, naive_utc, validation_error


def _owned_invoice(request) -> Invoice | None:
    return request.dbsession.execute(
        select(Invoice).where(
            Invoice.id == int(request.matchdict["id"]),
            Invoice.user_id == request.identity.id,
        )
    ).scalar_one_or_none()


def _owned_issued_invoice(request) -> Invoice | None:
    return request.dbsession.execute(
        select(Invoice).where(
            Invoice.id == int(request.matchdict["id"]),
            Invoice.user_id == request.identity.id,
            Invoice.draft.is_(False),
        )
    ).scalar_one_or_none()


def _referencing_periodic(request, invoice_id) -> Periodic | None:
    return request.dbsession.execute(
        select(Periodic).where(Periodic.template_id == invoice_id)
    ).scalar_one_or_none()


def _owned_client(request, client_id) -> Client | None:
    return request.dbsession.execute(
        select(Client).where(
            Client.id == client_id, Client.user_id == request.identity.id
        )
    ).scalar_one_or_none()


def _apply_payload(invoice: Invoice, data) -> None:
    """Copy the validated payload onto an invoice row (fresh or reused)."""
    for field in INVOICE_WRITABLE:
        if field in data:
            setattr(invoice, field, data[field])
    invoice.date_issued = naive_utc(invoice.date_issued)
    invoice.date_cleared = naive_utc(invoice.date_cleared)
    invoice.items = [
        InvoiceItem(
            pos=pos,
            desc=item["desc"],
            amount=item["amount"],
            quantity=item.get("quantity"),
            unit=item.get("unit"),
            vat_perc=item.get("vat_perc"),
        )
        for pos, item in enumerate(data.get("items", []), start=1)
    ]


def _build_invoice(request, data) -> Invoice:
    invoice = Invoice(user_id=request.identity.id)
    _apply_payload(invoice, data)
    return invoice


def _load_and_issue(request, *, draft: bool) -> Invoice | dict:
    """Shared by preview and create: validate payload, build a transient
    invoice, run the issuing pipeline. Returns an error dict on failure."""
    try:
        data = InvoiceSchema().load(request.json_body)
    except ValidationError as err:
        return validation_error(request, err)
    client = _owned_client(request, data["client_id"])
    if client is None:
        return json_error(request, 422, errors={"client_id": ["unknown client"]})
    # existing but user-restricted templates are reported as unknown
    template = INVOICE_TEMPLATES.get(data["template_id"])
    if template is None or not is_available(template, request.identity):
        return json_error(request, 422, errors={"template_id": ["unknown template"]})
    invoice = _build_invoice(request, data)
    invoice.draft = draft
    try:
        issuing.issue(
            request.dbsession,
            request.identity,
            client,
            invoice,
            with_due_date=data.get("with_due_date"),
        )
    except issuing.InvoiceValidationError as exc:
        return json_error(request, 422, errors=exc.errors)
    except PluginError as exc:
        return json_error(request, 409, error=str(exc))
    except IntegrityError:
        # concurrent first claim of a business year's numbering counter
        return json_error(request, 409, error="numbering conflict, please retry")
    return invoice


def _apply_draft(request, invoice: Invoice) -> Invoice | dict:
    """Store the payload on a DRAFT invoice: relaxed validation (partial),
    no placeholder substitution, no due-date resolution, no number, no
    rendering - drafts stay raw stencils; everything happens at issue."""
    payload = dict(request.json_body)
    payload.pop("draft", None)  # the routing flag, not a schema field
    try:
        data = InvoiceSchema().load(payload, partial=True)
    except ValidationError as err:
        return validation_error(request, err)
    if data.get("client_id") is not None:
        if _owned_client(request, data["client_id"]) is None:
            return json_error(request, 422, errors={"client_id": ["unknown client"]})
    template_id = data.get("template_id")
    if template_id:
        template = INVOICE_TEMPLATES.get(template_id)
        if template is None or not is_available(template, request.identity):
            return json_error(request, 422, errors={"template_id": ["unknown template"]})
    # a draft is a stencil, not a receivable: it cannot be "paid" (also
    # backed by the ck_draft_not_cleared CHECK constraint)
    if data.get("date_cleared") is not None:
        return json_error(
            request, 422,
            errors={"date_cleared": ["drafts cannot be marked as paid"]},
        )
    for field in INVOICE_WRITABLE:
        if field in data:
            setattr(invoice, field, data[field])
    invoice.date_issued = naive_utc(invoice.date_issued)
    invoice.date_cleared = naive_utc(invoice.date_cleared)
    if "items" in data:
        invoice.items = [
            InvoiceItem(pos=pos, desc=item["desc"], amount=item["amount"],
                        quantity=item.get("quantity"),
                        unit=item.get("unit"),
                        vat_perc=item.get("vat_perc"))
            for pos, item in enumerate(data["items"], start=1)
        ]
    invoice.draft = True
    return invoice


MATCH_CRITERIA = ("created", "issued", "service", "paid", "unpaid")


def _businessyear_window(request):
    """(label_year, lo, hi) for the requested business year - the year
    label is the anniversary's calendar year (as in numbering); lo/hi
    are datetime bounds [lo, hi). "current" resolves via today."""
    param = request.params.get("year", "current")
    user = request.identity
    if param == "current":
        start = user.date_current_businessyear_start or date(
            date.today().year, 1, 1
        )
        label = start.year
    else:
        label = int(param)  # ValueError handled by callers
        start, _ = user.businessyear_window(label)
    start, end = user.businessyear_window(label)
    return (
        label,
        datetime.combine(start, time.min),
        datetime.combine(end, time.min),
    )


def _basis_column(user):
    """The date that places an invoice in a business year for exports
    and summaries: issue date (Soll, § 16 UStG) or payment date (Ist,
    § 20 UStG) per the user's frozen taxation_basis setting."""
    return (
        Invoice.date_cleared if user.taxation_basis == "paid"
        else Invoice.date_issued
    )


def _year_membership(criterion: str, lo: datetime, hi: datetime):
    """The condition under which an invoice belongs to the business year
    [lo, hi) per one membership criterion (the list view's filter
    dropdown)."""
    if criterion == "created":
        return (Invoice.date_created >= lo) & (Invoice.date_created < hi)
    if criterion == "issued":
        return (Invoice.date_issued >= lo) & (Invoice.date_issued < hi)
    if criterion == "service":
        # any overlap with the window counts (partial periods included)
        return (
            Invoice.date_service_start.is_not(None)
            & (Invoice.date_service_start < hi.date())
            & (Invoice.date_service_end >= lo.date())
        )
    if criterion == "paid":
        return Invoice.date_cleared.is_not(None) & (
            (Invoice.date_cleared >= lo) & (Invoice.date_cleared < hi)
        )
    # "unpaid": still open as of that business year - issued before its
    # end and not cleared within it (old receivables surface)
    return (Invoice.date_issued < hi) & (
        Invoice.date_cleared.is_(None) | (Invoice.date_cleared >= hi)
    )


@view_config(route_name="api.invoices", renderer="json", request_method="GET", permission="view")
def list_invoices(request):
    """Invoices belonging to one year; the year is the page (as in gen1).
    Membership is the OR of the `match` criteria (default: all five -
    created/issued/service/paid/unpaid); ordering stays by issue date
    regardless."""
    try:
        year, lo, hi = _businessyear_window(request)
    except ValueError:
        return json_error(request, 400, error="invalid year")
    raw = request.params.get("match", "")
    criteria = tuple(m for m in raw.split(",") if m) or MATCH_CRITERIA
    unknown = [m for m in criteria if m not in MATCH_CRITERIA]
    if unknown:
        return json_error(request, 400, error=f"unknown match criteria: {unknown}")
    membership = or_(*[_year_membership(m, lo, hi) for m in criteria])

    base = select(Invoice).where(
        Invoice.user_id == request.identity.id, Invoice.draft.is_(False)
    )
    invoices = request.dbsession.execute(
        # newest first; id as tiebreak because date_issued is midnight for
        # form-issued invoices, so same-day invoices would otherwise sort
        # in unspecified storage order
        base.where(membership).order_by(
            Invoice.date_issued.desc(), Invoice.id.desc()
        )
    ).scalars().all()

    def _exists(condition) -> bool:
        stmt = select(func.count()).select_from(Invoice).where(
            Invoice.user_id == request.identity.id,
            Invoice.draft.is_(False),
            condition,
        )
        return request.dbsession.execute(stmt).scalar_one() > 0

    return {
        "year": year,
        "window_start": lo.date().isoformat(),
        "window_end": hi.date().isoformat(),
        "has_prev": _exists(Invoice.date_issued < lo),
        "has_next": _exists(Invoice.date_issued >= hi),
        "invoices": InvoiceSchema(many=True, exclude=("final",)).dump(invoices),
    }


@view_config(route_name="api.invoices_archive", renderer="json", request_method="GET", permission="view")
def archive_invoices(request):
    """Every issued document of one year as a ZIP - the list view's
    bulk export (one file per invoice, named by its number, timestamped
    with its issue date). Year selection mirrors list_invoices; drafts
    have no final document and no number, so they never appear."""
    import io
    import re as _re
    import zipfile

    from pyramid.response import Response

    try:
        year, lo, hi = _businessyear_window(request)
    except ValueError:
        return json_error(request, 400, error="invalid year")

    basis = _basis_column(request.identity)
    invoices = request.dbsession.execute(
        select(Invoice)
        .where(
            Invoice.user_id == request.identity.id,
            Invoice.draft.is_(False),
            basis.is_not(None),
            basis >= lo,
            basis < hi,
        )
        .order_by(Invoice.date_issued.asc(), Invoice.id.asc())
    ).scalars().all()
    invoices = [inv for inv in invoices if inv.final]
    if not invoices:
        return json_error(request, 404, error="no invoices in that year")

    extensions = {"application/pdf": ".pdf", "text/plain": ".txt"}
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as archive:
        for inv in invoices:
            template = INVOICE_TEMPLATES.get(inv.template_id)
            ext = extensions.get(getattr(template, "output_mime", None))
            if ext is None:  # unknown/removed plugin: sniff
                ext = ".pdf" if inv.final.startswith(b"%PDF") else ".bin"
            # numbers come from pluggable generators - keep filenames tame
            name = _re.sub(r"[^A-Za-z0-9._-]", "_", inv.number or str(inv.id))
            info = zipfile.ZipInfo(
                name + ext, date_time=inv.date_issued.timetuple()[:6]
            )
            info.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(info, inv.final)
    return Response(
        body=buf.getvalue(),
        content_type="application/zip",
        content_disposition=f'attachment; filename="invoices-{year}.zip"',
    )


@view_config(route_name="api.invoices_printout", renderer="json", request_method="GET", permission="view")
def printout_invoices(request):
    """One merged PDF of a year's issued PDF documents, served inline -
    the print counterpart of the ZIP archive: browsers cannot batch
    print dialogs, one document means one dialog. A PRINT RENDITION,
    not the archival documents: merging strips PDF/A conformance and
    e-invoice attachments (the originals keep them); non-PDF documents
    (the plain-text template) are not part of it."""
    import io

    import pikepdf
    from pyramid.response import Response

    try:
        year, lo, hi = _businessyear_window(request)
    except ValueError:
        return json_error(request, 400, error="invalid year")

    basis = _basis_column(request.identity)
    invoices = request.dbsession.execute(
        select(Invoice)
        .where(
            Invoice.user_id == request.identity.id,
            Invoice.draft.is_(False),
            basis.is_not(None),
            basis >= lo,
            basis < hi,
        )
        .order_by(Invoice.date_issued.asc(), Invoice.id.asc())
    ).scalars().all()
    pdfs = [inv.final for inv in invoices
            if inv.final and inv.final.startswith(b"%PDF")]
    if not pdfs:
        return json_error(request, 404, error="no printable documents in that year")

    merged = pikepdf.new()
    sources = []
    try:
        for final in pdfs:
            src = pikepdf.open(io.BytesIO(final))
            sources.append(src)  # must stay open until save()
            merged.pages.extend(src.pages)
        buf = io.BytesIO()
        merged.save(buf)
    finally:
        for src in sources:
            src.close()
        merged.close()
    return Response(
        body=buf.getvalue(),
        content_type="application/pdf",
        content_disposition=f'inline; filename="invoices-{year}.pdf"',
    )


@view_config(route_name="api.invoice_reminders_due", renderer="json", request_method="GET", permission="view")
def reminders_due(request):
    """Issued, unpaid, un-cancelled invoices whose reminder offer has
    arrived (remind_after set and reached) - the dashboard's payment
    cards. Cancellations chase nothing; muted invoices (remind_after
    NULL) are excluded. Oldest offer first."""
    today = date.today()
    rows = request.dbsession.execute(
        select(Invoice).where(
            Invoice.user_id == request.identity.id,
            Invoice.draft.is_(False),
            Invoice.cancels_id.is_(None),
            Invoice.date_cleared.is_(None),
            Invoice.remind_after.is_not(None),
            Invoice.remind_after <= today,
        ).order_by(Invoice.remind_after)
    ).scalars().all()
    # a cancelled invoice is chased no further (nothing to collect)
    rows = [inv for inv in rows if inv.cancelled is None]
    return InvoiceSchema(many=True, exclude=("final",)).dump(rows)


@view_config(route_name="api.invoice", renderer="json", request_method="GET", permission="view")
def get_invoice(request):
    invoice = _owned_invoice(request)
    if invoice is None:
        return json_error(request, 404, error="unknown invoice")
    dumped = InvoiceSchema().dump(invoice)
    if invoice.draft:
        periodic = _referencing_periodic(request, invoice.id)
        if periodic is not None:
            dumped["periodic_name"] = periodic.name
    return dumped


@view_config(route_name="api.invoice_preview", renderer="json", request_method="POST", permission="edit")
def preview_invoice(request):
    result = _load_and_issue(request, draft=True)
    if isinstance(result, dict):
        return result
    # transient on purpose: a preview must never reach the database
    return {
        "final": InvoiceSchema(only=("final",)).dump(result)["final"],
        "output_mime": INVOICE_TEMPLATES[result.template_id].output_mime,
    }


@view_config(route_name="api.invoice_drafts", renderer="json", request_method="GET", permission="view")
def list_drafts(request):
    """Drafts are year-independent stencils - deliberately NOT part of the
    year-paged invoice listing envelope."""
    drafts = request.dbsession.execute(
        select(Invoice)
        .where(Invoice.user_id == request.identity.id, Invoice.draft.is_(True))
        .order_by(Invoice.date_created.desc())
    ).scalars().all()
    dumped = InvoiceSchema(many=True, exclude=("final",)).dump(drafts)
    # a draft serving as a periodic's template is protected (no manual
    # issue/delete) - the listing says so instead of failing later
    references = dict(request.dbsession.execute(
        select(Periodic.template_id, Periodic.name).where(
            Periodic.user_id == request.identity.id
        )
    ).all())
    for entry in dumped:
        if entry["id"] in references:
            entry["periodic_name"] = references[entry["id"]]
    return dumped


@view_config(route_name="api.invoice_drafts", renderer="json", request_method="POST", permission="edit")
def create_draft(request):
    result = _apply_draft(request, Invoice(user_id=request.identity.id))
    if isinstance(result, dict):
        return result
    request.dbsession.add(result)
    request.dbsession.flush()
    request.response.status_int = 201
    return InvoiceSchema().dump(result)


@view_config(route_name="api.invoices", renderer="json", request_method="POST", permission="edit")
def create_invoice(request):
    """Issue directly. Draft creation lives at POST /api/invoices/drafts -
    the two flows share nothing but the URL prefix (partial vs full
    validation, no side effects vs number claim + render)."""
    result = _load_and_issue(request, draft=False)
    if isinstance(result, dict):
        return result
    request.dbsession.add(result)
    try:
        request.dbsession.flush()
    except IntegrityError:
        return json_error(
            request, 409, error="invoice number collision, please retry"
        )
    request.response.status_int = 201
    return InvoiceSchema().dump(result)


def _reissue_last(request, invoice: Invoice):
    """Edit the LAST invoice: same eligibility as deletion (highest
    claimed position of the current business year), executed as an
    atomic release-and-reissue on the SAME row - the position is handed
    back and immediately reclaimed, so the number stays and no gap can
    form. Everything runs in one transaction: a failed render or
    validation leaves the original invoice untouched. Like deletion,
    this is for slips that never reached anyone - the UI warns that a
    cancellation plus a new invoice is usually the correct instrument."""
    if invoice.cancels_id:
        return json_error(
            request, 409,
            error="cancellations cannot be edited - their content derives "
                  "from the cancelled invoice",
        )
    when = invoice.date_issued.date() if invoice.date_issued else None
    if when is None or request.identity.businessyear_start_for(when) != (
        request.identity.date_current_businessyear_start
    ):
        return json_error(
            request, 409,
            error="invoices of previous business years cannot be edited",
        )
    last = request.identity.deletable_invoice
    if last is None or last.id != invoice.id:
        return json_error(request, 409, error="only the last invoice can be edited")
    payload = dict(request.json_body)
    payload.pop("draft", None)  # the routing flag, not a schema field
    try:
        data = InvoiceSchema().load(payload)
    except ValidationError as err:
        return validation_error(request, err)
    client = _owned_client(request, data["client_id"])
    if client is None:
        return json_error(request, 422, errors={"client_id": ["unknown client"]})
    template = INVOICE_TEMPLATES.get(data["template_id"])
    if template is None or not is_available(template, request.identity):
        return json_error(request, 422, errors={"template_id": ["unknown template"]})

    muted = invoice.remind_after is None
    # hand the position back FIRST (keyed on the OLD date_issued); the
    # reissue below reclaims exactly it - rollback restores both together
    issuing.release_last_seq(request.dbsession, request.identity, invoice)
    invoice.number = None
    invoice.seq_position = None
    invoice.intermediate = None
    invoice.final = None
    # the XML belongs to the replaced document: issue() writes a new one
    # only while e-invoicing is on - re-issued with it off, a stale XML
    # kept the badge, the download and the mail attachment alive
    invoice.einvoice = None
    _apply_payload(invoice, data)
    try:
        issuing.issue(
            request.dbsession,
            request.identity,
            client,
            invoice,
            with_due_date=data.get("with_due_date"),
        )
        # issue() re-initialized the reminder offer as for a fresh
        # invoice; restore the user's bookkeeping: an explicit mute
        # survives, an existing notice history rewinds the offer
        if muted:
            invoice.remind_after = None
        elif invoice.payment_notices:
            reminders.recompute_remind_after(invoice)
        request.dbsession.flush()
    except issuing.InvoiceValidationError as exc:
        return json_error(request, 422, errors=exc.errors)
    except PluginError as exc:
        return json_error(request, 409, error=str(exc))
    except IntegrityError:
        return json_error(request, 409, error="numbering conflict, please retry")
    return InvoiceSchema().dump(invoice)


@view_config(route_name="api.invoice", renderer="json", request_method="PUT", permission="edit")
def update_invoice(request):
    """Drafts are fully editable (partial payloads); an ISSUED invoice is
    editable only while it is the last one - full payload, full pipeline,
    number reclaimed (see _reissue_last). Everything else stays immutable
    except date_cleared/remind_after via PATCH."""
    invoice = _owned_invoice(request)
    if invoice is None:
        return json_error(request, 404, error="unknown invoice")
    if not invoice.draft:
        return _reissue_last(request, invoice)
    result = _apply_draft(request, invoice)
    if isinstance(result, dict):
        return result
    return InvoiceSchema().dump(result)


@view_config(route_name="api.invoice_issue", renderer="json", request_method="POST", permission="edit")
def issue_draft(request):
    """Convert a draft into an issued invoice through the SAME pipeline as
    direct creation: validation, VAT checks, due-date resolution,
    placeholder substitution, number claim, rendering. The draft is
    consumed - the row becomes the final invoice."""
    invoice = _owned_invoice(request)
    if invoice is None:
        return json_error(request, 404, error="unknown invoice")
    if not invoice.draft:
        return json_error(request, 409, error="invoice is already issued")
    if invoice.client_id is None:
        return json_error(request, 422, errors={"client_id": ["a client is required to issue"]})
    if not invoice.template_id:
        return json_error(request, 422, errors={"template_id": ["a template is required to issue"]})
    periodic = _referencing_periodic(request, invoice.id)
    if periodic is not None:
        return json_error(
            request, 409,
            error=f'this draft is the template of periodic "{periodic.name}" - '
                  "issuing would consume it (issue via the periodic instead)",
        )
    if invoice.amount is None and not invoice.items:
        return json_error(request, 422, errors={"amount": ["an amount is required to issue"]})
    client = _owned_client(request, invoice.client_id)
    body = request.json_body if request.body else {}
    # the issue date is decided NOW: the request's date_issued (the form's
    # field, still freely selectable within the pipeline's bounds) or
    # today - never a date stored on the draft row, which only records
    # when the stencil was last saved and silently backdated invoices
    # issued from older drafts
    try:
        chosen = InvoiceSchema(only=("date_issued",), partial=True).load(
            {"date_issued": body["date_issued"]} if body.get("date_issued") else {}
        ).get("date_issued")
    except ValidationError as err:
        return validation_error(request, err)
    invoice.date_issued = (
        naive_utc(chosen) if chosen is not None
        # midnight: storage convention for form-issued invoices
        else datetime.combine(date.today(), time.min)
    )
    invoice.draft = False
    try:
        issuing.issue(
            request.dbsession,
            request.identity,
            client,
            invoice,
            with_due_date=body.get("with_due_date"),
        )
        request.dbsession.flush()
    except issuing.InvoiceValidationError as exc:
        return json_error(request, 422, errors=exc.errors)
    except PluginError as exc:
        return json_error(request, 409, error=str(exc))
    except IntegrityError:
        return json_error(request, 409, error="numbering conflict, please retry")
    return InvoiceSchema().dump(invoice)


@view_config(route_name="api.invoice", renderer="json", request_method="PATCH", permission="edit")
def patch_invoice(request):
    """The mutable attributes of an issued invoice: date_cleared (paid /
    refunded), remind_after (snooze or mute the reminder offer) and
    comment (the internal note - IMS-only, never on the document, hence
    editable on ANY issued invoice, cancellations included, regardless
    of position or business year)."""
    invoice = _owned_issued_invoice(request)
    if invoice is None:
        return json_error(request, 404, error="unknown invoice")
    body = dict(request.json_body)
    if "remind_after" in body:
        raw = body.pop("remind_after")
        if raw is None:
            invoice.remind_after = None  # muted
        else:
            try:
                invoice.remind_after = date.fromisoformat(str(raw))
            except ValueError:
                return json_error(
                    request, 422,
                    errors={"remind_after": ["Not a valid date."]},
                )
        if not body:
            return InvoiceSchema().dump(invoice)
    try:
        data = InvoiceSchema(only=("date_cleared", "comment"), partial=True).load(body)
    except ValidationError as err:
        return validation_error(request, err)
    if "comment" in data:
        invoice.comment = data["comment"]
        if "date_cleared" not in data:
            return InvoiceSchema().dump(invoice)
    cleared = naive_utc(data.get("date_cleared"))
    # DAY granularity on purpose: the picker submits midnight while a
    # cancellation's date_issued carries a clock time (utcnow at
    # creation) - datetime comparison rejected same-day clearing
    if cleared is not None and cleared.date() < invoice.date_issued.date():
        return json_error(
            request,
            422,
            errors={"date_cleared": ["Invoice can't be cleared before it has been issued"]},
        )
    if (
        cleared is not None
        and invoice.cancels is not None
        and (
            invoice.cancels.date_cleared is None
            or cleared.date() < invoice.cancels.date_cleared.date()
        )
    ):
        # a refund cannot precede the payment it returns (same day is fine)
        return json_error(
            request,
            422,
            errors={"date_cleared": [
                f"Refund requires the original invoice {invoice.cancels.number} "
                "to be marked as paid first, and cannot be dated before that payment"
            ]},
        )
    invoice.date_cleared = cleared
    return InvoiceSchema().dump(invoice)


@view_config(route_name="api.invoice", renderer="json", request_method="DELETE", permission="edit")
def delete_invoice(request):
    invoice = _owned_invoice(request)
    if invoice is None:
        return json_error(request, 404, error="unknown invoice")
    if invoice.draft:
        periodic = _referencing_periodic(request, invoice.id)
        if periodic is not None:
            return json_error(
                request, 409,
                error=f'this draft is the template of periodic "{periodic.name}" - '
                      "stop the periodic first",
            )
        # no number was claimed - drafts delete freely
        request.dbsession.delete(invoice)
        request.response.status_int = 204
        return request.response
    # closed business years are immutable: the freed position of an
    # old-year invoice could never be reused (only the current year's
    # counter is ever claimed), leaving a permanent gap in that year's
    # numbering. gen1 allowed this; gen2 does not.
    when = invoice.date_issued.date() if invoice.date_issued else None
    if when is None or request.identity.businessyear_start_for(when) != (
        request.identity.date_current_businessyear_start
    ):
        return json_error(
            request,
            409,
            error="invoices of previous business years cannot be deleted",
        )
    # "last" means the highest CLAIMED sequence position, not the latest
    # date_issued: dates are caller-chosen within the year, and releasing
    # any other position would corrupt the counter
    last = request.identity.deletable_invoice
    if last is None or last.id != invoice.id:
        return json_error(request, 409, error="only the last invoice can be deleted")
    request.dbsession.delete(invoice)
    # give the position back to the numbering counter: the number of a
    # deleted last invoice is reused, so no gap appears
    issuing.release_last_seq(request.dbsession, request.identity, invoice)
    request.response.status_int = 204
    return request.response


@view_config(route_name="api.invoice_einvoice", renderer="json", request_method="GET", permission="view")
def download_einvoice(request):
    """The bare XRechnung XML (for B2G portals that refuse hybrids; the
    hybrid PDF in `final` already contains the same data)."""
    from pyramid.response import Response

    invoice = _owned_issued_invoice(request)
    if invoice is None or not invoice.einvoice:
        return json_error(request, 404, error="no e-invoice for this invoice")
    return Response(
        invoice.einvoice,
        content_type="application/xml",
        content_disposition=(
            f'attachment; filename="{invoice.number}-xrechnung.xml"'
        ),
    )


@view_config(route_name="api.invoice_email", renderer="json", request_method="GET", permission="view")
def invoice_email_draft(request):
    """The editable e-mail draft for the send dialog: recipient (client's
    address), subject and body, pre-filled per the client override / the
    localized default with ::placeholders:: resolved."""
    invoice = _owned_issued_invoice(request)
    if invoice is None:
        return json_error(request, 404, error="unknown invoice")
    client = _owned_client(request, invoice.client_id)
    if client is None:
        return json_error(request, 422, error="the invoice has no client to e-mail")
    return email_service.invoice_email_draft(request.identity, client, invoice)


@view_config(route_name="api.invoice_email", renderer="json", request_method="POST", permission="edit")
def send_invoice_email(request):
    """Send an issued invoice to the given recipient over the user's SMTP.
    `attachments` picks the parts like the download menu does: any
    non-empty subset of "document" (for e-invoices the hybrid PDF) and
    "xml" (e-invoices only); absent means everything the invoice has.
    Refuses when SMTP is unconfigured or the recipient is missing."""
    user = request.identity
    cfg = email_service.config_from_user(user)
    if not cfg.configured:
        return json_error(
            request, 422,
            error="e-mail is not configured - set up SMTP in the settings first",
        )
    invoice = _owned_issued_invoice(request)
    if invoice is None:
        return json_error(request, 404, error="unknown invoice")
    body = request.json_body or {}
    to = (body.get("to") or "").strip()
    if not to:
        return json_error(request, 422, errors={"to": ["A recipient is required"]})
    attachments = body.get("attachments", list(email_service.ATTACHMENTS))
    if (not isinstance(attachments, list) or not attachments
            or not all(isinstance(a, str) and a in email_service.ATTACHMENTS
                       for a in attachments)):
        return json_error(request, 422, errors={"attachments": [
            "Choose at least one of: " + ", ".join(email_service.ATTACHMENTS)]})
    if "xml" in attachments and not invoice.einvoice:
        if body.get("attachments") is not None:
            return json_error(request, 422, errors={"attachments": [
                "Only e-invoices have an XRechnung XML"]})
        attachments = ["document"]
    try:
        email_service.send_invoice_email(
            cfg, user, invoice, to,
            body.get("subject") or "", body.get("body") or "",
            attachments,
        )
    except email_service.EmailError as exc:
        return json_error(request, 422, error=str(exc))
    return {"ok": True, "to": to}


@view_config(route_name="api.invoice_cancel", renderer="json", request_method="POST", permission="edit")
def cancel_invoice(request):
    invoice = _owned_issued_invoice(request)
    if invoice is None:
        return json_error(request, 404, error="unknown invoice")
    if invoice.cancels is not None or invoice.cancelled is not None:
        return json_error(
            request, 409, error="invoice is already cancelled or is a cancellation"
        )
    client = _owned_client(request, invoice.client_id)
    cancellation = issuing.make_cancellation(invoice)
    # optional prose overrides (the cancellation form): everything else
    # stays derived from the original by construction - the payload is
    # never trusted for amounts, treatment or parties
    if request.body:
        try:
            payload = request.json_body
        except ValueError:
            payload = {}
        try:
            prose = InvoiceSchema(
                only=("salutation", "body", "footer", "valediction", "signature",
                      "buyer_reference", "order_reference"),
                partial=True,
            ).load(payload)
        except ValidationError as err:
            return validation_error(request, err)
        for field, value in prose.items():
            # e-invoice references default to the ORIGINAL's (copied by
            # make_cancellation); only a given value overrides them
            if field in ("buyer_reference", "order_reference") and not value:
                continue
            setattr(cancellation, field, value or None)
    request.dbsession.add(cancellation)
    try:
        # flush also so the cancels relation resolves for rendering; the
        # unique constraint on cancels_id stops a concurrent second cancel
        # that passed the check above before we committed
        request.dbsession.flush()
        issuing.issue(request.dbsession, request.identity, client, cancellation)
        request.dbsession.flush()
    except IntegrityError:
        return json_error(
            request, 409, error="invoice is already cancelled or is a cancellation"
        )
    except issuing.InvoiceValidationError as exc:
        # e.g. the client's VAT ID was removed after a reverse-charge
        # invoice was issued; the cancellation must state it too
        return json_error(request, 422, errors=exc.errors)
    except PluginError as exc:
        return json_error(request, 409, error=str(exc))
    return InvoiceSchema().dump(cancellation)


@view_config(route_name="api.stats_monthly", renderer="json", request_method="GET", permission="view")
def stats_monthly(request):
    """Issued and cleared totals per month of a BUSINESS year (which may
    start on any day), aggregated in SQL (gen1 downloaded all invoices
    and aggregated in the browser). `months` carries the window's month
    numbers in order so the chart labels follow the business year."""
    try:
        year, lo, hi = _businessyear_window(request)
    except ValueError:
        return json_error(request, 400, error="invalid year")

    # the 12 (year, month) buckets of the window, in window order
    buckets = []
    y, m = lo.year, lo.month
    while (y, m) < (hi.year, hi.month) or len(buckets) < 1:
        buckets.append((y, m))
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
        if len(buckets) > 12:  # safety: windows are one year long
            break

    def sums(column) -> list[float]:
        rows = request.dbsession.execute(
            select(
                extract("year", column), extract("month", column),
                func.sum(Invoice.amount),
            )
            .where(
                Invoice.user_id == request.identity.id,
                Invoice.draft.is_(False),
                column.is_not(None),
                column >= lo,
                column < hi,
            )
            .group_by(extract("year", column), extract("month", column))
        ).all()
        by_bucket = {(int(y), int(m)): float(total) for y, m, total in rows}
        return [by_bucket.get(b, 0.0) for b in buckets]

    return {
        "year": year,
        "months": [m for _, m in buckets],
        "issued": sums(Invoice.date_issued),
        "cleared": sums(Invoice.date_cleared),
    }
