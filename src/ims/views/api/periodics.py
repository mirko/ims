from marshmallow import ValidationError
from pyramid.view import view_config
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from ...models import Client, Invoice, Periodic
from ...plugins import PluginError
from ...schemas import InvoiceSchema, PeriodicSchema
from ...schemas.periodic import PERIODIC_FROZEN_AFTER_ISSUE, PERIODIC_WRITABLE
from ...services import issuing
from . import json_error, validation_error


@view_config(route_name="api.periodics", renderer="json", request_method="GET", permission="view")
def list_periodics(request):
    periodics = request.dbsession.execute(
        select(Periodic).where(Periodic.user_id == request.identity.id)
    ).scalars()
    return PeriodicSchema(many=True).dump(periodics)


@view_config(route_name="api.periodic_issue", renderer="json", request_method="POST", permission="edit")
def issue_periodic(request):
    periodic = request.dbsession.execute(
        select(Periodic).where(
            Periodic.id == int(request.matchdict["id"]),
            Periodic.user_id == request.identity.id,
        )
    ).scalar_one_or_none()
    if periodic is None:
        return json_error(request, 404, error="unknown periodic")
    if periodic.date_issue is None:
        return json_error(request, 409, error="periodic is not due yet")
    if periodic.template.items:
        return json_error(
            request, 409, error="periodic invoices with items are not supported yet"
        )
    client = request.dbsession.execute(
        select(Client).where(
            Client.id == periodic.template.client_id,
            Client.user_id == request.identity.id,
        )
    ).scalar_one_or_none()
    if client is None:
        return json_error(request, 409, error="periodic references an unknown client")

    invoice = issuing.make_from_periodic(periodic)  # before times_issued changes
    # conditional increment: a plain `times_issued += 1` loses the update
    # when two requests race and the same period would be billed twice
    if not issuing.claim_periodic_run(request.dbsession, periodic):
        return json_error(request, 409, error="periodic was issued concurrently")
    try:
        issuing.issue(request.dbsession, request.identity, client, invoice)
        request.dbsession.add(invoice)
        request.dbsession.flush()
    except issuing.InvoiceValidationError as exc:
        return json_error(request, 422, errors=exc.errors)
    except PluginError as exc:
        return json_error(request, 412, exception=str(exc))
    except IntegrityError:
        return json_error(request, 409, error="numbering conflict, please retry")
    return {
        "periodic": PeriodicSchema().dump(periodic),
        "invoice": InvoiceSchema(exclude=("final",)).dump(invoice),
    }


def _owned_periodic(request) -> Periodic | None:
    return request.dbsession.execute(
        select(Periodic).where(
            Periodic.id == int(request.matchdict["id"]),
            Periodic.user_id == request.identity.id,
        )
    ).scalar_one_or_none()


def _validate_template_draft(request, template_id) -> dict | None:
    """The template must be the user's own DRAFT, complete enough to issue
    (client/template/amount), without items (unsupported by decision), and
    not already claimed by another periodic. Returns an error response or
    None."""
    draft = request.dbsession.execute(
        select(Invoice).where(
            Invoice.id == template_id,
            Invoice.user_id == request.identity.id,
        )
    ).scalar_one_or_none()
    if draft is None or not draft.draft:
        return json_error(request, 422, errors={"template_id": ["not one of your drafts"]})
    if draft.items:
        return json_error(
            request, 422,
            errors={"template_id": ["periodic invoices with items are not supported yet"]},
        )
    missing = [
        field for field, value in (
            ("client", draft.client_id), ("template", draft.template_id),
            ("amount", draft.amount),
        ) if not value
    ]
    if missing:
        return json_error(
            request, 422,
            errors={"template_id": [f"the draft is incomplete ({', '.join(missing)} required)"]},
        )
    claimed = request.dbsession.execute(
        select(Periodic).where(Periodic.template_id == template_id)
    ).scalar_one_or_none()
    if claimed is not None and str(claimed.id) != request.matchdict.get("id", ""):
        return json_error(
            request, 422,
            errors={"template_id": ["this draft is already the template of another periodic"]},
        )
    return None


@view_config(route_name="api.periodics", renderer="json", request_method="POST", permission="edit")
def create_periodic(request):
    try:
        data = PeriodicSchema().load(request.json_body)
    except ValidationError as err:
        return validation_error(request, err)
    error = _validate_template_draft(request, data["template_id"])
    if error is not None:
        return error
    periodic = Periodic(user_id=request.identity.id)
    for field in PERIODIC_WRITABLE:
        if field in data:
            setattr(periodic, field, data[field])
    request.dbsession.add(periodic)
    request.dbsession.flush()
    request.response.status_int = 201
    return PeriodicSchema().dump(periodic)


@view_config(route_name="api.periodic", renderer="json", request_method="PUT", permission="edit")
def update_periodic(request):
    periodic = _owned_periodic(request)
    if periodic is None:
        return json_error(request, 404, error="unknown periodic")
    try:
        data = PeriodicSchema().load(request.json_body)
    except ValidationError as err:
        return validation_error(request, err)
    if periodic.times_issued:
        frozen = [
            f for f in PERIODIC_FROZEN_AFTER_ISSUE
            if f in data and data[f] != getattr(periodic, f)
        ]
        if frozen:
            return json_error(
                request, 422,
                errors={f: ["frozen once invoices were issued - stop this periodic and create a new one"] for f in frozen},
            )
    if data.get("template_id") != periodic.template_id:
        error = _validate_template_draft(request, data["template_id"])
        if error is not None:
            return error
    for field in PERIODIC_WRITABLE:
        if field in data:
            setattr(periodic, field, data[field])
    return PeriodicSchema().dump(periodic)


@view_config(route_name="api.periodic", renderer="json", request_method="DELETE", permission="edit")
def delete_periodic(request):
    """Stopping = deleting (decision 2026-07-08): issued invoices remain,
    the template draft is released (becomes an ordinary draft again)."""
    periodic = _owned_periodic(request)
    if periodic is None:
        return json_error(request, 404, error="unknown periodic")
    request.dbsession.delete(periodic)
    request.response.status_int = 204
    return request.response
