from marshmallow import ValidationError
from pyramid.view import view_config
from sqlalchemy import select

from ...models import Invoice, User
from ...plugins import NUMBER_GENERATORS, is_available
from ...schemas import UserSchema
from ...schemas.user import USER_WRITABLE
from ...security import hash_password
from ...services import email as email_service
from . import json_error, validation_error

# Settings that define the numbering/taxation of the running business year;
# frozen while it contains effective invoices (gen1 only disabled the form
# fields client-side). The business-year anchor itself is stricter: frozen
# forever once ANY invoice exists - see update_current.
FROZEN_WHEN_ACTIVE = (
    "invoice_nr_generator_id",
    "currency",
    "vats_id",
    # switching Soll-/Ist-Versteuerung mid-year would tear the year's
    # exports/summaries in two; § 20 switches take effect at year
    # boundaries anyway
    "taxation_basis",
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

    # The business-year anchor is immutable once any invoice exists (even
    # a cancelled one, since its number lives on): changing the anchor
    # re-partitions the year windows, and two windows starting in the same
    # calendar year would restart sequence positions under the same number
    # prefix - a duplicate that the unique index would turn into an
    # unresolvable 409 loop. A real-world business-year change is a fiscal
    # event; model it as a new account if it ever happens.
    if data["date_businessyear_start"] != user.date_businessyear_start:
        has_invoice = request.dbsession.execute(
            select(Invoice.id)
            .where(Invoice.user_id == user.id, Invoice.draft.is_(False))
            .limit(1)
        ).scalar_one_or_none()
        if has_invoice is not None:
            return json_error(
                request,
                422,
                errors={
                    "date_businessyear_start": [
                        "The business year start cannot be changed once "
                        "invoices exist"
                    ]
                },
            )

    # KNOWN RESIDUAL RACE (accepted): this freeze is a read-then-write
    # check, unlike the numbering itself (see services/issuing.py, which
    # serializes on the invoice_sequences row). If this settings update
    # runs concurrently with the issuance of the FIRST invoice of a
    # business year, businessyear_active can read False here while the
    # invoice commits in parallel, and a frozen field (e.g. the number
    # generator) changes although the year just became active. The same
    # window applies to the any-invoice check on the anchor above. Both
    # requests must come from the same account within the same instant;
    # the numbering stays gap-free and duplicate-free either way, because
    # the counter row - not these settings - is the source of truth for
    # sequence positions. If this ever needs to be airtight, claim the
    # write lock first by UPDATEing the user's current invoice_sequences
    # row before evaluating businessyear_active.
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
    # SMTP password, like the login password: only overwrite when a value
    # is submitted - a blank field keeps the stored one, so the settings
    # form need not round-trip the secret. An explicit null clears it.
    if "smtp_password" in data and data["smtp_password"]:
        user.smtp_password = data["smtp_password"]
    elif data.get("smtp_password", "unset") is None:
        user.smtp_password = None

    return UserSchema().dump(user)


@view_config(route_name="api.user_smtp_test", renderer="json",
             request_method="POST", permission="edit")
def smtp_test(request):
    """Test SMTP settings the user is still editing (before they are
    saved). Body: host, port, encryption, username, password (blank
    reuses the stored one), and mode: "connection" (connect + auth only)
    or "test_email" (send a message to the user's own address)."""
    user = request.identity
    body = request.json_body or {}
    encryption = body.get("encryption")
    if encryption not in ("none", "starttls", "ssltls"):
        return json_error(request, 422, errors={"encryption": ["Choose an encryption mode"]})
    try:
        port = int(body.get("port") or 0)
    except (TypeError, ValueError):
        return json_error(request, 422, errors={"port": ["Not a valid port"]})
    if not body.get("host"):
        return json_error(request, 422, errors={"host": ["A host is required"]})

    cfg = email_service.SmtpConfig(
        host=body["host"], port=port, encryption=encryption,
        username=body.get("username") or None,
        # blank password on the form -> use the stored one (so a test
        # need not re-enter the secret)
        password=body.get("password") or user.smtp_password or None,
    )
    mode = body.get("mode", "connection")
    try:
        if mode == "test_email":
            email_service.send_test_email(cfg, user)
        else:
            email_service.test_connection(cfg)
    except email_service.EmailError as exc:
        return json_error(request, 422, error=str(exc))
    return {"ok": True}
