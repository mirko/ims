from marshmallow import Schema, fields, validate


class PaymentNoticeSchema(Schema):
    id = fields.Integer(dump_only=True)
    invoice_id = fields.Integer(dump_only=True)
    name = fields.String(dump_only=True)
    template_id = fields.String(dump_only=True)
    date_created = fields.DateTime(dump_only=True)
    date_deadline = fields.Date(dump_only=True)


class PaymentNoticeCreateSchema(Schema):
    """Creation payload: the frame plus TRANSIENT prose (flows through
    rendering, never stored - the frozen PDF is the record)."""

    name = fields.String(required=True, validate=validate.Length(min=1, max=64))
    date_deadline = fields.Date(allow_none=True, load_default=None)
    salutation = fields.String(allow_none=True, load_default=None)
    body = fields.String(allow_none=True, load_default=None)
    valediction = fields.String(allow_none=True, load_default=None)
    signature = fields.String(allow_none=True, load_default=None)
