from marshmallow import Schema, ValidationError, fields, validate, validates_schema

from .. import refdata

# the fixed item columns whose captions a preset (or invoice) may relabel
HEADER_KEYS = ("quantity", "desc", "amount")


def clean_headers(value: dict | None, field: str = "headers") -> dict | None:
    """Validate and normalize a captions dict: known keys, string values,
    whitespace-trimmed, empties dropped; None when nothing remains. Header
    identity is by CONTENT (the same-type rule compares these dicts), so
    normalization here keeps invisible whitespace from splitting types."""
    if not value:
        return None
    cleaned = {}
    for key, caption in value.items():
        if key not in HEADER_KEYS:
            raise ValidationError(f"Unknown item column: {key}", field)
        if caption is None:
            continue
        if not isinstance(caption, str):
            raise ValidationError(f"{key} caption must be a string", field)
        caption = caption.strip()
        if caption:
            cleaned[key] = caption
    return cleaned or None


class ItemPresetRowSchema(Schema):
    desc = fields.String(required=True, validate=validate.Length(min=1))
    # prefills; blank rows in the editor are stripped client-side, an
    # amount without a description is meaningless and rejected here
    amount = fields.Decimal(places=2, as_string=True, allow_none=True)
    vat_perc = fields.Decimal(places=2, as_string=True, allow_none=True)


class ItemPresetSchema(Schema):
    id = fields.Integer(dump_only=True)
    date_created = fields.DateTime(dump_only=True)

    name = fields.String(required=True, validate=validate.Length(min=1, max=64))
    language = fields.String(required=True)
    items = fields.List(fields.Nested(ItemPresetRowSchema), load_default=list)
    gross = fields.Boolean(load_default=False)
    headers = fields.Dict(load_default=dict, allow_none=True)
    # default for the invoice's quantities mode when this preset opens
    # the item table (first item)
    quantities = fields.Boolean(load_default=True)

    @validates_schema
    def check_language(self, data, **kwargs):
        value = data.get("language")
        if value and refdata.parse_locale(value) is None:
            raise ValidationError(f"Unknown language: {value}", "language")

    @validates_schema
    def check_headers(self, data, **kwargs):
        data["headers"] = clean_headers(data.get("headers")) or {}

    @validates_schema
    def stringify_row_decimals(self, data, **kwargs):
        # rows persist into a JSON column, which cannot hold Decimal -
        # validated above, stored as plain strings
        for row in data.get("items") or []:
            for key in ("amount", "vat_perc"):
                if row.get(key) is not None:
                    row[key] = str(row[key])


ITEM_PRESET_WRITABLE = ("name", "language", "items", "gross", "headers", "quantities")
