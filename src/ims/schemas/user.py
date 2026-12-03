from marshmallow import Schema, ValidationError, fields, pre_load, validate, validates_schema

from .. import refdata
from .invoice import _RelatedInvoiceSchema
from .validators import member_of, normalize_vat_id_field, normalized_bic, normalized_iban


class UserSchema(Schema):
    id = fields.Integer(dump_only=True)
    admin = fields.Boolean(dump_only=True)  # nobody self-promotes to admin
    date_created = fields.DateTime(dump_only=True)

    username = fields.String(required=True, validate=validate.Length(min=5, max=64))
    password = fields.String(
        load_only=True, validate=validate.Length(min=8, max=128)
    )
    password_2 = fields.String(load_only=True)

    entity = fields.Integer(required=True, validate=validate.Range(min=0, max=2))
    name = fields.String(required=True, validate=validate.Length(min=1, max=64))
    name_first = fields.String(allow_none=True, validate=validate.Length(max=64))
    street = fields.String(required=True, validate=validate.Length(min=1, max=64))
    house_nr = fields.String(required=True, validate=validate.Length(min=1, max=8))
    zip_code = fields.String(required=True, validate=validate.Length(min=1, max=8))
    city = fields.String(required=True, validate=validate.Length(min=1, max=64))
    country_id = fields.String(
        required=True, validate=member_of(refdata.countries, "country")
    )
    email = fields.Email(allow_none=True)

    # optional contact details, shown on template letterheads when set
    www = fields.String(allow_none=True, validate=validate.Length(max=64))
    phone = fields.String(
        allow_none=True, validate=validate.Regexp(r"^\+?[0-9 /-]*$")
    )
    mobile = fields.String(
        allow_none=True, validate=validate.Regexp(r"^\+?[0-9 /-]*$")
    )

    # Issuer tax identifiers; exactly one appears on each invoice,
    # resolved by treatment (see issuing.resolve_tax_ids).
    # The Steuernummer is mandatory - every German business has one and
    # it is the universal fallback identifier. At most ONE of the EU
    # identifiers may be stored (see check_eu_identifier): a USt-IdNr
    # wins on invoices anyway, so storing both adds nothing.
    tax_number = fields.String(
        required=True, validate=validate.Length(min=1, max=32)
    )
    vat_id = fields.String(allow_none=True, validate=validate.Length(max=32))
    ku_id = fields.String(allow_none=True, validate=validate.Length(max=32))

    # payment details, printed on invoices when set
    bank_name = fields.String(allow_none=True, validate=validate.Length(max=64))
    iban = fields.String(allow_none=True)
    bic = fields.String(allow_none=True)

    # Zahlungsziel default in days (0 = due immediately)
    default_payment_days = fields.Integer(
        load_default=14, validate=validate.Range(min=0, max=365)
    )
    # whether new invoices carry a due date by default
    default_due_notice = fields.Boolean(load_default=True)
    # issue e-invoices (ZUGFeRD XRECHNUNG profile); the seller data this
    # depends on (phone/mobile, IBAN) is required here when the toggle is on
    # (check_einvoice_requirements). Per-invoice / per-client requirements
    # stay at issue time (see issuing._check_einvoice_requirements).
    einvoice = fields.Boolean(load_default=False)
    # Soll- vs Ist-Versteuerung; frozen while the business year is active
    taxation_basis = fields.String(
        load_default="issued",
        validate=validate.OneOf(("issued", "paid")),
    )

    date_businessyear_start = fields.Date(required=True)
    invoice_nr_generator_id = fields.String(required=True)  # checked in the view
    currency = fields.String(
        required=True, validate=member_of(refdata.currencies, "currency")
    )
    vats_id = fields.String(
        required=True,
        allow_none=True,
        validate=member_of(refdata.vat_rates, "VAT scheme"),
    )
    locale_interface = fields.String(allow_none=True)
    locale_invoices = fields.String(required=True)
    defaults = fields.Dict(allow_none=True)

    # outbound e-mail (SMTP); all optional. The password is LOAD-ONLY -
    # never dumped back to the client (a blank submission keeps the
    # stored one, handled in the view); `smtp_configured` is the
    # dump-only readback of whether email is set up.
    smtp_host = fields.String(allow_none=True, validate=validate.Length(max=128))
    smtp_port = fields.Integer(allow_none=True, validate=validate.Range(min=1, max=65535))
    smtp_encryption = fields.String(
        allow_none=True, validate=validate.OneOf(["none", "starttls", "ssltls"])
    )
    smtp_username = fields.String(allow_none=True, validate=validate.Length(max=128))
    smtp_password = fields.String(
        load_only=True, allow_none=True, validate=validate.Length(max=256)
    )
    smtp_bcc_self = fields.Boolean(load_default=False)
    smtp_configured = fields.Function(
        lambda obj: bool(obj.smtp_host and obj.smtp_encryption), dump_only=True
    )

    # derived, dump only
    set_up = fields.Boolean(dump_only=True)
    name_full = fields.String(dump_only=True)
    businessyear_active = fields.Boolean(dump_only=True)
    date_current_businessyear_start = fields.Date(dump_only=True)
    date_next_businessyear_start = fields.Date(dump_only=True)
    last_invoice = fields.Nested(_RelatedInvoiceSchema, dump_only=True)
    # the one invoice the delete rule currently allows (highest claimed
    # sequence position in the current business year); None otherwise
    deletable_invoice = fields.Nested(_RelatedInvoiceSchema, dump_only=True)
    no_vat = fields.Function(lambda obj: obj.vats_id is None, dump_only=True)
    vats = fields.Function(
        lambda obj: refdata.vat_rates()[obj.vats_id]["rates"]
        if obj.vats_id in refdata.vat_rates()
        else None,
        dump_only=True,
    )
    country = fields.Function(
        lambda obj: refdata.countries().get(obj.country_id), dump_only=True
    )

    @pre_load
    def canonical_vat_id(self, data, **kwargs):
        return normalize_vat_id_field(data)

    @validates_schema
    def check_passwords(self, data, **kwargs):
        pw, pw2 = data.get("password"), data.get("password_2")
        if (pw is None) != (pw2 is None) or (pw is not None and pw != pw2):
            raise ValidationError("Passwords do not match", "password")
        data.pop("password_2", None)

    @validates_schema
    def check_locales(self, data, **kwargs):
        for field in ("locale_invoices", "locale_interface"):
            value = data.get(field)
            if value and refdata.parse_locale(value) is None:
                raise ValidationError(f"Unknown locale: {value}", field)

    @validates_schema
    def check_bank_details(self, data, **kwargs):
        try:
            if data.get("iban"):
                data["iban"] = normalized_iban(data["iban"])
        except ValidationError as err:
            raise ValidationError(err.messages, "iban")
        try:
            if data.get("bic"):
                data["bic"] = normalized_bic(data["bic"])
        except ValidationError as err:
            raise ValidationError(err.messages, "bic")

    @validates_schema
    def check_eu_identifier(self, data, **kwargs):
        if data.get("vat_id") and data.get("ku_id"):
            raise ValidationError(
                "Provide either the USt-IdNr or the KU-IdNr, not both "
                "(the USt-IdNr would be the one printed on invoices)",
                "ku_id",
            )
        # the EU small business scheme presupposes a § 19-type profile
        if data.get("ku_id") and data.get("vats_id") is not None:
            raise ValidationError(
                "A Kleinunternehmer-IdNr requires the small business "
                "profile (no VAT scheme configured)",
                "ku_id",
            )

    @validates_schema
    def check_einvoice_requirements(self, data, **kwargs):
        # E-invoices (XRechnung) need seller data plain invoices do not.
        # Enforce it when the toggle is saved so the invariant "einvoice on
        # => phone/mobile + IBAN present" always holds; the invoice issue
        # path then need not re-check the seller (see VAT.md). Both fields
        # are reported together so the form need not be fixed twice.
        if not data.get("einvoice"):
            return
        errors = {}
        if not (data.get("phone") or data.get("mobile")):
            errors["phone"] = ["A phone or mobile number is required for e-invoices"]
        if not data.get("iban"):
            errors["iban"] = ["An IBAN is required for e-invoices"]
        if errors:
            raise ValidationError(errors)

    @validates_schema
    def check_businessyear_anchor(self, data, **kwargs):
        # A business year anchored on Feb 29 has no anniversary in three
        # out of four years; every convention for the missing day is
        # arbitrary and drifts somewhere. Refuse the anchor instead.
        start = data.get("date_businessyear_start")
        if start and start.month == 2 and start.day == 29:
            raise ValidationError(
                "A business year cannot start on Feb 29 (the day does not "
                "exist in most years); pick Feb 28 or Mar 1",
                "date_businessyear_start",
            )


USER_WRITABLE = (
    "username",
    "entity",
    "name",
    "name_first",
    "street",
    "house_nr",
    "zip_code",
    "city",
    "country_id",
    "email",
    "www",
    "phone",
    "mobile",
    "tax_number",
    "vat_id",
    "ku_id",
    "bank_name",
    "iban",
    "bic",
    "default_payment_days",
    "default_due_notice",
    "date_businessyear_start",
    "invoice_nr_generator_id",
    "currency",
    "vats_id",
    "locale_interface",
    "locale_invoices",
    "defaults",
    "einvoice",
    "taxation_basis",
    "smtp_host",
    "smtp_port",
    "smtp_encryption",
    "smtp_username",
    "smtp_bcc_self",
    # smtp_password is NOT here - the view keeps the stored one on a blank
    # submission, like the login password
)
