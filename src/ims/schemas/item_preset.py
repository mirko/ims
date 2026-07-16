from marshmallow import Schema, ValidationError, fields, validate, validates_schema

from .. import refdata
from .validators import member_of

# the fixed item columns whose captions a preset (or invoice) may relabel
HEADER_KEYS = ("quantity", "desc")


def clean_headers(value: dict | None, field: str = "headers") -> dict | None:
    """Validate and normalize a captions dict: known keys, string values,
    whitespace-trimmed, empties dropped; None when nothing remains. Header
    identity is by CONTENT (the same-type rule compares these dicts), so
    normalization here keeps invisible whitespace from splitting types."""
    if not value:
        return None
    cleaned = {}
    for key, caption in value.items():
        if key == "amount":
            # accepted-and-dropped for compatibility: the amount caption
            # became static (Summe/Preis by quantity mode) on 2026-07-16;
            # stored presets/drafts and older clients may still send it
            continue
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


class ItemPresetSchema(Schema):
    id = fields.Integer(dump_only=True)
    date_created = fields.DateTime(dump_only=True)

    name = fields.String(required=True, validate=validate.Length(min=1, max=64))
    language = fields.String(required=True)
    desc = fields.String(allow_none=True)
    amount = fields.Decimal(places=2, as_string=True, allow_none=True)
    gross = fields.Boolean(load_default=False)
    vat_perc = fields.Decimal(places=2, as_string=True, allow_none=True)
    # UN/ECE Rec 20 unit of measure prefill (e-invoice BT-130)
    unit = fields.String(
        allow_none=True, validate=member_of(refdata.units, "unit code")
    )
    headers = fields.Dict(load_default=dict, allow_none=True)
    # default for the invoice's quantities mode when this preset opens
    # the item table (first item)
    quantities = fields.Boolean(load_default=True)
    # internal note: catalog-only, never rendered (desc is what prints)
    comment = fields.String(allow_none=True)

    @validates_schema
    def check_language(self, data, **kwargs):
        value = data.get("language")
        if value and refdata.parse_locale(value) is None:
            raise ValidationError(f"Unknown language: {value}", "language")

    @validates_schema
    def check_headers(self, data, **kwargs):
        data["headers"] = clean_headers(data.get("headers")) or {}


ITEM_PRESET_WRITABLE = ("name", "language", "desc", "amount", "gross", "vat_perc", "unit", "headers", "quantities", "comment")
