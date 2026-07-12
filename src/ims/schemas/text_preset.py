from marshmallow import Schema, ValidationError, fields, validate, validates_schema

from .. import refdata

# prose fields a preset may provide; anything else is rejected. "subject"
# is the reminder letter's printed subject/escalation label (reminder
# presets only in the UI; the preset NAME is just the catalog label)
PROSE_FIELDS = ("subject", "salutation", "body", "footer", "valediction", "payment_terms", "payment_terms_no_due", "signature")
# fields carrying entity-gendered variants ([organisation, Mr., Mrs.])
GENDERED = ("salutation", "body", "valediction")


class TextPresetSchema(Schema):
    id = fields.Integer(dump_only=True)
    date_created = fields.DateTime(dump_only=True)

    name = fields.String(required=True, validate=validate.Length(min=1, max=64))
    language = fields.String(required=True)
    strings = fields.Dict(load_default=dict)
    reminder = fields.Boolean(load_default=False)
    # internal note: catalog-only, never rendered (document text lives in
    # strings; this deliberately does not)
    comment = fields.String(allow_none=True)

    @validates_schema
    def check_language(self, data, **kwargs):
        value = data.get("language")
        if value and refdata.parse_locale(value) is None:
            raise ValidationError(f"Unknown language: {value}", "language")

    @validates_schema
    def check_strings(self, data, **kwargs):
        strings = data.get("strings") or {}
        for key, value in strings.items():
            if key not in PROSE_FIELDS:
                raise ValidationError(f"Unknown prose field: {key}", "strings")
            if value is None:
                # explicit null: the preset DESELECTS this field (as
                # opposed to absent = fall through to the baseline)
                continue
            if key in GENDERED:
                ok = isinstance(value, list) and len(value) <= 3 and all(
                    isinstance(v, str) for v in value
                )
                if not ok:
                    raise ValidationError(
                        f"{key} must be a list of up to 3 strings "
                        "(organisation, Mr., Mrs.)",
                        "strings",
                    )
            elif not isinstance(value, str):
                raise ValidationError(f"{key} must be a string", "strings")


TEXT_PRESET_WRITABLE = ("name", "language", "strings", "reminder", "comment")
