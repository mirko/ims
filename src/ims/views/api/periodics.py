from pyramid.view import view_config
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from ...models import Client, Periodic
from ...plugins import PluginError
from ...schemas import InvoiceSchema, PeriodicSchema
from ...services import issuing
from . import json_error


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
