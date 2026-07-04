from marshmallow import Schema, fields

from .invoice import InvoiceSchema


class PeriodicSchema(Schema):
    id = fields.Integer(dump_only=True)
    user_id = fields.Integer(dump_only=True)
    name = fields.String(dump_only=True)
    interval = fields.Integer(dump_only=True)
    date_first = fields.Date(dump_only=True)
    times_issued = fields.Integer(dump_only=True)
    pre_post = fields.Boolean(dump_only=True)

    date_issue = fields.Date(dump_only=True)
    date_last = fields.Date(dump_only=True)
    date_service_start = fields.Date(dump_only=True)
    date_service_end = fields.Date(dump_only=True)

    template = fields.Nested(InvoiceSchema(exclude=("final",)), dump_only=True)
