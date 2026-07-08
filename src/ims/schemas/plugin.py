from marshmallow import Schema, fields


class NumberGeneratorSchema(Schema):
    id = fields.String(dump_only=True)
    version = fields.String(dump_only=True)
    name = fields.String(dump_only=True)
    desc = fields.String(dump_only=True)
    examples = fields.Raw(dump_only=True)


class InvoiceTemplateSchema(Schema):
    id = fields.String(dump_only=True)
    version = fields.String(dump_only=True)
    name = fields.String(dump_only=True)
    desc = fields.String(dump_only=True)
    features = fields.Raw(dump_only=True)
    deprecated = fields.Function(
        lambda obj: bool(getattr(obj, "deprecated", False)), dump_only=True
    )
    output_mime = fields.String(dump_only=True)
