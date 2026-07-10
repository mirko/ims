from decimal import Decimal

from marshmallow import ValidationError
from pyramid.view import view_config
from sqlalchemy import func, select

from ...models import Client, Invoice
from ...schemas import ClientSchema
from ...schemas.client import CLIENT_WRITABLE
from . import json_error, validation_error


def _owned_client(request) -> Client | None:
    return request.dbsession.execute(
        select(Client).where(
            Client.id == int(request.matchdict["id"]),
            Client.user_id == request.identity.id,
        )
    ).scalar_one_or_none()


@view_config(route_name="api.clients", renderer="json", request_method="GET", permission="view")
def list_clients(request):
    clients = request.dbsession.execute(
        select(Client)
        .where(Client.user_id == request.identity.id)
        .order_by(Client.name)
    ).scalars()
    return ClientSchema(many=True).dump(clients)


@view_config(route_name="api.clients", renderer="json", request_method="POST", permission="edit")
def create_client(request):
    try:
        data = ClientSchema().load(request.json_body)
    except ValidationError as err:
        return validation_error(request, err)
    client = Client(user_id=request.identity.id)
    for field in CLIENT_WRITABLE:
        if field in data:
            setattr(client, field, data[field])
    request.dbsession.add(client)
    request.dbsession.flush()
    request.response.status_int = 201
    return ClientSchema().dump(client)


@view_config(route_name="api.client", renderer="json", request_method="GET", permission="view")
def get_client(request):
    client = _owned_client(request)
    if client is None:
        return json_error(request, 404, error="unknown client")
    return ClientSchema().dump(client)


@view_config(route_name="api.client", renderer="json", request_method="PUT", permission="edit")
def update_client(request):
    client = _owned_client(request)
    if client is None:
        return json_error(request, 404, error="unknown client")
    try:
        data = ClientSchema().load(request.json_body)
    except ValidationError as err:
        return validation_error(request, err)
    for field in CLIENT_WRITABLE:
        if field in data:
            setattr(client, field, data[field])
    return ClientSchema().dump(client)


@view_config(route_name="api.client", renderer="json", request_method="DELETE", permission="edit")
def delete_client(request):
    client = _owned_client(request)
    if client is None:
        return json_error(request, 404, error="unknown client")
    has_invoices = request.dbsession.execute(
        select(Invoice.id).where(Invoice.client_id == client.id).limit(1)
    ).scalar_one_or_none()
    if has_invoices is not None:
        return json_error(
            request, 409, error="client has invoices and can't be deleted"
        )
    request.dbsession.delete(client)
    request.response.status_int = 204
    return request.response


@view_config(route_name="api.client_summary", renderer="json", request_method="GET", permission="view")
def client_summary(request):
    """Issued/paid/outstanding totals, computed by the database (gen1
    shipped every amount to the browser and summed in JavaScript)."""
    client = _owned_client(request)
    if client is None:
        return json_error(request, 404, error="unknown client")
    base = select(func.coalesce(func.sum(Invoice.amount), 0)).where(
        Invoice.client_id == client.id,
        Invoice.user_id == request.identity.id,
        Invoice.draft.is_(False),
    )
    issued = request.dbsession.execute(base).scalar_one()
    paid = request.dbsession.execute(
        base.where(Invoice.date_cleared.is_not(None))
    ).scalar_one()
    issued, paid = Decimal(issued), Decimal(paid)
    return {
        "issued": str(issued),
        "paid": str(paid),
        "outstanding": str(issued - paid),
    }
