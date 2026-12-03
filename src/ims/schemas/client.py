from marshmallow import Schema, fields, pre_load, validate

from .. import refdata
from .validators import member_of, normalize_vat_id_field


class ClientSchema(Schema):
    id = fields.Integer(dump_only=True)
    user_id = fields.Integer(dump_only=True)

    # 0 = organisation, 1 = male, 2 = female
    entity = fields.Integer(
        load_default=0, validate=validate.Range(min=0, max=2)
    )
    name = fields.String(required=True, validate=validate.Length(min=1, max=64))
    name_first = fields.String(
        allow_none=True, validate=validate.Length(max=64)
    )
    street = fields.String(required=True, validate=validate.Length(min=1, max=64))
    # gen1 enforced digits-only zip codes and "12a"-style house numbers;
    # both are wrong outside Germany.
    house_nr = fields.String(required=True, validate=validate.Length(min=1, max=8))
    zip_code = fields.String(required=True, validate=validate.Length(min=1, max=8))
    city = fields.String(required=True, validate=validate.Length(min=1, max=64))
    country_id = fields.String(
        required=True, validate=member_of(refdata.countries, "country")
    )
    phone = fields.String(
        allow_none=True, validate=validate.Regexp(r"^\+?[0-9 /-]*$")
    )
    mobile = fields.String(
        allow_none=True, validate=validate.Regexp(r"^\+?[0-9 /-]*$")
    )
    email = fields.Email(allow_none=True)
    # VAT identification number, e.g. DE123456789; must be present before
    # a reverse-charge invoice can be issued to this client
    vat_id = fields.String(allow_none=True, validate=validate.Length(max=32))
    # e-invoice buyer reference (BT-10; Leitweg-ID for B2G); required
    # on save and at issue while the user's e-invoice setting is on
    buyer_reference = fields.String(allow_none=True, validate=validate.Length(max=64))
    # internal note: IMS-only, never rendered (same idiom everywhere)
    comment = fields.String(allow_none=True)
    # per-client override of the invoice-e-mail subject/body; empty = the
    # built-in localized default (services/email.py). Never printed.
    email_subject = fields.String(allow_none=True, validate=validate.Length(max=256))
    email_body = fields.String(allow_none=True)

    # BZSt eVatR verification state (server-managed; POST .../vat-check)
    vat_check_status = fields.String(dump_only=True)
    vat_check_at = fields.DateTime(dump_only=True)
    vat_check_result = fields.Dict(dump_only=True)

    date_created = fields.DateTime(dump_only=True)
    name_full = fields.String(dump_only=True)
    country = fields.Function(
        lambda obj: refdata.countries().get(obj.country_id), dump_only=True
    )

    @pre_load
    def canonical_vat_id(self, data, **kwargs):
        return normalize_vat_id_field(data)


CLIENT_WRITABLE = (
    "entity",
    "name",
    "name_first",
    "street",
    "house_nr",
    "zip_code",
    "city",
    "country_id",
    "phone",
    "mobile",
    "email",
    "vat_id",
    "buyer_reference",
    "comment",
    "email_subject",
    "email_body",
)
