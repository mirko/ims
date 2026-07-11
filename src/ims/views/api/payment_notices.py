from marshmallow import ValidationError
from pyramid.view import view_config
from sqlalchemy import select

from ...models import Client, Invoice, PaymentNotice
from ...plugins import INVOICE_TEMPLATES, PluginError
from ...schemas import PaymentNoticeCreateSchema, PaymentNoticeSchema
from ...services import reminders
from . import json_error, validation_error


@view_config(route_name="api.invoice_notices", renderer="json", request_method="POST", permission="edit")
def create_notice(request):
    """Create a payment reminder for an overdue (or simply unpaid) issued
    invoice. Prose in the payload is transient - rendered, never stored."""
    invoice = request.dbsession.execute(
        select(Invoice).where(
            Invoice.id == int(request.matchdict["id"]),
            Invoice.user_id == request.identity.id,
            Invoice.draft.is_(False),
        )
    ).scalar_one_or_none()
    if invoice is None:
        return json_error(request, 404, error="unknown invoice")
    if invoice.cancels_id is not None:
        return json_error(request, 409, error="cancellations chase no payment")
    if invoice.cancelled is not None:
        return json_error(request, 409, error="the invoice is cancelled - nothing to chase")
    if invoice.date_cleared is not None:
        return json_error(request, 409, error="the invoice is already paid")
    try:
        data = PaymentNoticeCreateSchema().load(request.json_body)
    except ValidationError as err:
        return validation_error(request, err)
    client = request.dbsession.execute(
        select(Client).where(
            Client.id == invoice.client_id, Client.user_id == request.identity.id
        )
    ).scalar_one_or_none()
    if client is None:
        return json_error(request, 409, error="the invoice has no client")
    prose = {f: data.get(f) for f in reminders.PROSE_FIELDS}
    try:
        notice = reminders.create_notice(
            request.dbsession, request.identity, client, invoice,
            name=data["name"], prose=prose,
        )
    except PluginError as exc:
        return json_error(request, 409, error=str(exc))
    request.response.status_int = 201
    return PaymentNoticeSchema().dump(notice)


def _owned_notice(request) -> PaymentNotice | None:
    return request.dbsession.execute(
        select(PaymentNotice).where(
            PaymentNotice.id == int(request.matchdict["id"]),
            PaymentNotice.user_id == request.identity.id,
        )
    ).scalar_one_or_none()


@view_config(route_name="api.payment_notice", renderer="json", request_method="PUT", permission="edit")
def update_notice(request):
    """Re-author a notice: new name/prose, freshly rendered document in
    the same row. The stored letter date and the history position stay."""
    notice = _owned_notice(request)
    if notice is None:
        return json_error(request, 404, error="unknown notice")
    try:
        data = PaymentNoticeCreateSchema().load(request.json_body)
    except ValidationError as err:
        return validation_error(request, err)
    client = request.dbsession.execute(
        select(Client).where(
            Client.id == notice.invoice.client_id,
            Client.user_id == request.identity.id,
        )
    ).scalar_one_or_none()
    if client is None:
        return json_error(request, 409, error="the invoice has no client")
    prose = {f: data.get(f) for f in reminders.PROSE_FIELDS}
    try:
        notice = reminders.update_notice(
            request.dbsession, request.identity, client, notice,
            name=data["name"], prose=prose,
        )
    except PluginError as exc:
        return json_error(request, 409, error=str(exc))
    return PaymentNoticeSchema().dump(notice)


@view_config(route_name="api.payment_notice", renderer="json", request_method="DELETE", permission="edit")
def delete_notice(request):
    notice = _owned_notice(request)
    if notice is None:
        return json_error(request, 404, error="unknown notice")
    # only the most recent notice may go: later letters reference the
    # history (::reminder_count::/::reminder_ordinal:: are frozen into
    # them), so removing a middle one would falsify what they state.
    # Deliberately not pedantic: same-timestamp peers are all deletable.
    invoice = notice.invoice
    if any(n.date_created > notice.date_created for n in invoice.payment_notices):
        return json_error(
            request, 409,
            error="only the most recent reminder can be deleted - later "
                  "reminders reference the history this one is part of",
        )
    # removal from the collection deletes the row (delete-orphan) and
    # lets the recompute see the post-deletion state
    invoice.payment_notices.remove(notice)
    reminders.recompute_remind_after(invoice)
    request.response.status_int = 204
    return request.response


@view_config(route_name="api.payment_notice", renderer="json", request_method="GET", permission="view")
def get_notice(request):
    from base64 import b64encode

    notice = _owned_notice(request)
    if notice is None:
        return json_error(request, 404, error="unknown notice")
    template = INVOICE_TEMPLATES.get(notice.template_id)
    dumped = PaymentNoticeSchema().dump(notice)
    dumped["final"] = b64encode(notice.final).decode("ascii") if notice.final else None
    dumped["output_mime"] = template.output_mime if template else "application/pdf"
    return dumped
