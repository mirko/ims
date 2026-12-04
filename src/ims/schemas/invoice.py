from base64 import b64encode

from marshmallow import Schema, ValidationError, fields, validate, validates_schema

from .. import refdata
from .client import ClientSchema
from .item_preset import clean_headers
from .plugin import InvoiceTemplateSchema, NumberGeneratorSchema
from .validators import member_of


def _vat_abs_repr(obj):
    """`vat_abs` is either None, a Decimal, or {vat_perc: Decimal}."""
    value = obj.vat_abs
    if value is None:
        return None
    if isinstance(value, dict):
        return {str(k): str(v) for k, v in value.items()}
    return str(value)


class _RelatedInvoiceSchema(Schema):
    """Minimal view of a cancelled/cancelling invoice."""

    id = fields.Integer(dump_only=True)
    number = fields.String(dump_only=True)
    date_issued = fields.DateTime(dump_only=True)
    # the ORIGINAL's paid state: a cancellation can only be "refunded"
    # once the original was actually paid
    date_cleared = fields.DateTime(dump_only=True)
    amount = fields.Decimal(places=2, as_string=True, dump_only=True)


class InvoiceItemSchema(Schema):
    pos = fields.Integer(dump_only=True)  # server renumbers on save
    desc = fields.String(required=True, validate=validate.Length(min=1))
    # with a quantity: price per unit; the line total derives (qty x each)
    amount = fields.Decimal(places=2, as_string=True, required=True)
    # any quantity goes: negative is a deduction line (-2 hours at the
    # regular rate), 0 is a free line (shows the price, totals 0.00) -
    # None still means "no quantity" (the amount IS the line)
    quantity = fields.Decimal(places=3, as_string=True, allow_none=True)
    # UN/ECE Rec 20 unit of measure (e-invoice BT-130); absent = the
    # e-invoice mapping defaults to C62 ("one")
    unit = fields.String(
        allow_none=True, validate=member_of(refdata.units, "unit code")
    )
    vat_perc = fields.Decimal(places=2, as_string=True, allow_none=True)

    no_vat = fields.Boolean(dump_only=True)
    line_total = fields.Decimal(places=2, as_string=True, dump_only=True)
    vat_abs = fields.Decimal(places=2, as_string=True, dump_only=True)
    amount_gross = fields.Decimal(places=2, as_string=True, dump_only=True)


class InvoiceSchema(Schema):
    id = fields.Integer(dump_only=True)
    user_id = fields.Integer(dump_only=True)
    draft = fields.Boolean(dump_only=True)
    number = fields.String(dump_only=True)
    nr_generator_id = fields.String(dump_only=True)
    date_created = fields.DateTime(dump_only=True)

    client_id = fields.Integer(required=True, allow_none=True, validate=validate.Range(min=1))
    template_id = fields.String(required=True)  # existence checked in the view
    date_issued = fields.DateTime(required=True)
    date_service_start = fields.Date(required=True)
    date_service_end = fields.Date(required=True)
    date_cleared = fields.DateTime(allow_none=True)
    # due date (Zahlungsziel); computed from the user's default when absent
    date_due = fields.Date(allow_none=True)
    # tri-state, load only: true = due date (explicit or computed),
    # false = deliberately no due date at all, absent/null = the user's
    # default_due_notice setting decides
    with_due_date = fields.Boolean(allow_none=True, load_default=None, load_only=True)
    amount = fields.Decimal(places=2, as_string=True, required=True)
    vat_perc = fields.Decimal(places=2, as_string=True, allow_none=True)
    vat_treatment = fields.String(
        load_default="standard",
        validate=member_of(lambda: refdata.VAT_TREATMENTS, "VAT treatment"),
    )
    salutation = fields.String(allow_none=True)
    body = fields.String(allow_none=True)
    footer = fields.String(allow_none=True)
    valediction = fields.String(allow_none=True)
    payment_terms = fields.String(allow_none=True)
    signature = fields.String(allow_none=True)
    # internal note: stored and shown in the frontend only, never rendered
    comment = fields.String(allow_none=True)
    # e-invoice line name for one-sum invoices (EN 16931 BT-153): the
    # synthetic lump-sum line's description; not on paper documents
    amount_desc = fields.String(allow_none=True)
    # e-invoice references (BT-10 / BT-13), see models.invoice
    buyer_reference = fields.String(allow_none=True, validate=validate.Length(max=64))
    order_reference = fields.String(allow_none=True, validate=validate.Length(max=64))
    items = fields.Nested(InvoiceItemSchema, many=True, load_default=list)
    # column captions for the item table; validated/normalized like the
    # preset's headers (same-type identity is content comparison)
    item_headers = fields.Dict(allow_none=True)

    # reminders: when to (re-)offer (NULL = muted); notice facts derived
    remind_after = fields.Date(dump_only=True)
    notice_count = fields.Integer(dump_only=True)
    last_notice_name = fields.String(dump_only=True)

    # derived / related, dump only
    # position claimed from the business-year numbering counter (None on
    # drafts); the delete rule keys on the HIGHEST position
    seq_position = fields.Integer(dump_only=True)
    no_vat = fields.Boolean(dump_only=True)
    # an embedded XRechnung exists (the XML itself downloads separately)
    has_einvoice = fields.Function(
        lambda obj: obj.einvoice is not None, dump_only=True
    )
    with_quantities = fields.Boolean(dump_only=True)
    amount_gross = fields.Decimal(places=2, as_string=True, dump_only=True)
    vat_abs = fields.Function(_vat_abs_repr, dump_only=True)
    final = fields.Function(
        lambda obj: b64encode(obj.final).decode("ascii") if obj.final else None,
        dump_only=True,
    )
    client = fields.Nested(ClientSchema, dump_only=True)
    template = fields.Nested(InvoiceTemplateSchema, dump_only=True)
    nr_generator = fields.Nested(NumberGeneratorSchema, dump_only=True)
    payment_notices = fields.Nested(
        "PaymentNoticeSchema", many=True, dump_only=True
    )
    cancels = fields.Nested(_RelatedInvoiceSchema, dump_only=True)
    cancelled = fields.Nested(_RelatedInvoiceSchema, dump_only=True)

    @validates_schema
    def check_service_period(self, data, **kwargs):
        start, end = data.get("date_service_start"), data.get("date_service_end")
        if start and end and end < start:
            raise ValidationError(
                "Date of service can't end before it started", "date_service_end"
            )

    @validates_schema
    def check_date_cleared(self, data, **kwargs):
        issued, cleared = data.get("date_issued"), data.get("date_cleared")
        if issued and cleared and cleared < issued:
            raise ValidationError(
                "Invoice can't be cleared before it has been issued", "date_cleared"
            )

    @validates_schema
    def check_vat_consistency(self, data, **kwargs):
        # invoice-level VAT only applies when there are no items
        if data.get("items") and data.get("vat_perc") is not None:
            data["vat_perc"] = None

    @validates_schema
    def check_item_headers(self, data, **kwargs):
        if "item_headers" in data:
            data["item_headers"] = clean_headers(
                data["item_headers"], field="item_headers"
            )

    @validates_schema
    def check_quantities(self, data, **kwargs):
        # all-or-nothing: a mix of with- and without-quantity items has no
        # sound interpretation (is the bare amount a unit price or a line?)
        items = data.get("items") or []
        with_qty = [i for i in items if i.get("quantity") is not None]
        if with_qty and len(with_qty) != len(items):
            raise ValidationError(
                "Either all items state a quantity or none does", "items"
            )


INVOICE_WRITABLE = (
    "client_id",
    "template_id",
    "date_issued",
    "date_service_start",
    "date_service_end",
    "date_cleared",
    "date_due",
    "amount",
    "vat_perc",
    "vat_treatment",
    "item_headers",
    "salutation",
    "body",
    "footer",
    "valediction",
    "payment_terms",
    "signature",
    "comment",
    "amount_desc",
    "buyer_reference",
    "order_reference",
)
