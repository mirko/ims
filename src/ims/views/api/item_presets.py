from marshmallow import ValidationError
from pyramid.view import view_config
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from ...models import ItemPreset
from ...schemas import ItemPresetSchema, apply_fields
from ...schemas.item_preset import ITEM_PRESET_WRITABLE
from . import json_error, validation_error


def _owned_preset(request) -> ItemPreset | None:
    return request.dbsession.execute(
        select(ItemPreset).where(
            ItemPreset.id == int(request.matchdict["id"]),
            ItemPreset.user_id == request.identity.id,
        )
    ).scalar_one_or_none()


@view_config(route_name="api.item_presets", renderer="json", request_method="GET", permission="view")
def list_presets(request):
    presets = request.dbsession.execute(
        select(ItemPreset)
        .where(ItemPreset.user_id == request.identity.id)
        .order_by(ItemPreset.name)
    ).scalars()
    return ItemPresetSchema(many=True).dump(presets)


@view_config(route_name="api.item_presets", renderer="json", request_method="POST", permission="edit")
def create_preset(request):
    try:
        data = ItemPresetSchema().load(request.json_body)
    except ValidationError as err:
        return validation_error(request, err)
    preset = ItemPreset(user_id=request.identity.id)
    apply_fields(preset, data, ITEM_PRESET_WRITABLE)
    request.dbsession.add(preset)
    try:
        request.dbsession.flush()
    except IntegrityError:
        return json_error(request, 422, errors={"name": ["Name already in use"]})
    request.response.status_int = 201
    return ItemPresetSchema().dump(preset)


@view_config(route_name="api.item_preset", renderer="json", request_method="PUT", permission="edit")
def update_preset(request):
    preset = _owned_preset(request)
    if preset is None:
        return json_error(request, 404, error="No such item preset")
    try:
        data = ItemPresetSchema().load(request.json_body)
    except ValidationError as err:
        return validation_error(request, err)
    apply_fields(preset, data, ITEM_PRESET_WRITABLE)
    try:
        request.dbsession.flush()
    except IntegrityError:
        return json_error(request, 422, errors={"name": ["Name already in use"]})
    return ItemPresetSchema().dump(preset)


@view_config(route_name="api.item_preset", renderer="json", request_method="DELETE", permission="edit")
def delete_preset(request):
    preset = _owned_preset(request)
    if preset is None:
        return json_error(request, 404, error="No such item preset")
    request.dbsession.delete(preset)
    request.response.status_int = 204
    return request.response
