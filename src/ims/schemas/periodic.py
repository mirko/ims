from marshmallow import Schema, fields, validate

from .invoice import InvoiceSchema


class PeriodicSchema(Schema):
    id = fields.Integer(dump_only=True)
    user_id = fields.Integer(dump_only=True)
    times_issued = fields.Integer(dump_only=True)

    name = fields.String(required=True, validate=validate.Length(min=1, max=128))
    # the template DRAFT (ownership and draft-ness checked in the view)
    template_id = fields.Integer(required=True, validate=validate.Range(min=1))
    # billing interval in months
    interval = fields.Integer(
        required=True, validate=validate.Range(min=1, max=36)
    )
    date_first = fields.Date(required=True)
    # False = invoice BEFORE the service period, True = after it
    pre_post = fields.Boolean(load_default=False)
    # internal note: IMS-only, never rendered (same idiom everywhere)
    comment = fields.String(allow_none=True)

    date_issue = fields.Date(dump_only=True)
    date_last = fields.Date(dump_only=True)
    date_service_start = fields.Date(dump_only=True)
    date_service_end = fields.Date(dump_only=True)

    template = fields.Nested(InvoiceSchema(exclude=("final",)), dump_only=True)


# name and comment are always editable; the schedule (and the template
# reference) freezes once invoices were issued - service periods derive
# from the anchor, editing it would silently shift already-billed periods
PERIODIC_WRITABLE = ("name", "template_id", "interval", "date_first", "pre_post", "comment")
PERIODIC_FROZEN_AFTER_ISSUE = ("template_id", "interval", "date_first", "pre_post")
