from marshmallow import ValidationError
from pyramid.view import view_config
from sqlalchemy import select

from ...models import User
from ...plugins import NUMBER_GENERATORS, is_available
from ...schemas import UserSchema
from ...schemas.user import USER_WRITABLE
from ...security import hash_password
from . import json_error, validation_error

# Settings that define the numbering/taxation of the running business year;
# frozen once an invoice has been issued in it. gen1 only disabled the form
# fields client-side.
FROZEN_WHEN_ACTIVE = (
    "invoice_nr_generator_id",
    "currency",
    "vats_id",
    "date_businessyear_start",
)


@view_config(route_name="api.user", renderer="json", request_method="GET", permission="view")
def get_current(request):
    return UserSchema().dump(request.identity)


@view_config(route_name="api.user", renderer="json", request_method="PUT", permission="edit")
def update_current(request):
    user = request.identity
    try:
        data = UserSchema().load(request.json_body)
    except ValidationError as err:
        return validation_error(request, err)

    # an existing but user-restricted generator is reported as unknown on
    # purpose: its existence is nobody else's business
    generator = NUMBER_GENERATORS.get(data["invoice_nr_generator_id"])
    if generator is None or not is_available(generator, user):
        return json_error(
            request,
            422,
            errors={"invoice_nr_generator_id": ["Unknown number generator"]},
        )

    if user.businessyear_active:
        frozen = [
            f for f in FROZEN_WHEN_ACTIVE if data.get(f) != getattr(user, f)
        ]
        if frozen:
            return json_error(
                request,
                422,
                errors={
                    f: ["Setting is frozen while the business year is active"]
                    for f in frozen
                },
            )

    if data["username"] != user.username:
        duplicate = request.dbsession.execute(
            select(User.id).where(User.username == data["username"])
        ).scalar_one_or_none()
        if duplicate is not None:
            return json_error(
                request, 422, errors={"username": ["Username is already taken"]}
            )

    for field in USER_WRITABLE:
        if field in data:
            setattr(user, field, data[field])
    if data.get("password"):
        user.password_hash = hash_password(data["password"])

    return UserSchema().dump(user)
