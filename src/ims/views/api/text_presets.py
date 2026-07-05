from marshmallow import ValidationError
from pyramid.view import view_config
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from ...models import TextPreset
from ...schemas import TextPresetSchema, apply_fields
from ...schemas.text_preset import TEXT_PRESET_WRITABLE
from . import json_error, validation_error


def _owned_preset(request) -> TextPreset | None:
    return request.dbsession.execute(
        select(TextPreset).where(
            TextPreset.id == int(request.matchdict["id"]),
            TextPreset.user_id == request.identity.id,
        )
    ).scalar_one_or_none()


@view_config(route_name="api.text_presets", renderer="json", request_method="GET", permission="view")
def list_presets(request):
    presets = request.dbsession.execute(
        select(TextPreset)
        .where(TextPreset.user_id == request.identity.id)
        .order_by(TextPreset.name)
    ).scalars()
    return TextPresetSchema(many=True).dump(presets)


@view_config(route_name="api.text_presets", renderer="json", request_method="POST", permission="edit")
def create_preset(request):
    try:
        data = TextPresetSchema().load(request.json_body)
    except ValidationError as err:
        return validation_error(request, err)
    preset = TextPreset(user_id=request.identity.id)
    apply_fields(preset, data, TEXT_PRESET_WRITABLE)
    request.dbsession.add(preset)
    try:
        request.dbsession.flush()
    except IntegrityError:
        return json_error(request, 422, errors={"name": ["Name already in use"]})
    request.response.status_int = 201
    return TextPresetSchema().dump(preset)


@view_config(route_name="api.text_preset", renderer="json", request_method="PUT", permission="edit")
def update_preset(request):
    preset = _owned_preset(request)
    if preset is None:
        return json_error(request, 404, error="No such text preset")
    try:
        data = TextPresetSchema().load(request.json_body)
    except ValidationError as err:
        return validation_error(request, err)
    apply_fields(preset, data, TEXT_PRESET_WRITABLE)
    try:
        request.dbsession.flush()
    except IntegrityError:
        return json_error(request, 422, errors={"name": ["Name already in use"]})
    return TextPresetSchema().dump(preset)


@view_config(route_name="api.text_preset", renderer="json", request_method="DELETE", permission="edit")
def delete_preset(request):
    preset = _owned_preset(request)
    if preset is None:
        return json_error(request, 404, error="No such text preset")
    # a dangling default reference would silently prefill nothing
    user = request.identity
    if (user.defaults or {}).get("text_preset_id") == preset.id:
        defaults = dict(user.defaults)
        defaults.pop("text_preset_id", None)
        user.defaults = defaults
    request.dbsession.delete(preset)
    request.response.status_int = 204
    return request.response
