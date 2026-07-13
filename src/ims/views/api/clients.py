from marshmallow import ValidationError
from pyramid.view import view_config
from sqlalchemy import select

from ...models import Client, Invoice
from ...schemas import ClientSchema
from ...schemas.client import CLIENT_WRITABLE
from . import json_error, validation_error


def _einvoice_gaps(request, data) -> dict | None:
    """While the user issues e-invoices, clients must carry the data the
    XRechnung CIUS mandates (e-mail = BT-49, buyer reference = BT-10) -
    enforced on SAVE so gaps surface early, and again at issue time."""
    if not request.identity.einvoice:
        return None
    errors = {}
    if not data.get("email"):
        errors["email"] = ["required while e-invoices are enabled"]
    if not data.get("buyer_reference"):
        errors["buyer_reference"] = ["required while e-invoices are enabled"]
    return errors or None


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
    gaps = _einvoice_gaps(request, data)
    if gaps:
        return json_error(request, 422, errors=gaps)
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
    gaps = _einvoice_gaps(request, data)
    if gaps:
        return json_error(request, 422, errors=gaps)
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


