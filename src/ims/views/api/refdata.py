from pyramid.view import view_config

from ... import refdata
from ...l10n import catalog_languages, prose_defaults
from ...plugins import INVOICE_TEMPLATES, NUMBER_GENERATORS, available_to
from ...schemas import InvoiceTemplateSchema, NumberGeneratorSchema
from ...services.issuing import PROSE_PLACEHOLDERS
from ...services.reminders import REMINDER_PLACEHOLDERS


@view_config(
    route_name="api.refdata", renderer="json", request_method="GET", permission="view"
)
def get_refdata(request):
    """All static reference data in one response (gen1 spread this over
    seven endpoints the settings page had to fetch individually)."""
    user = request.identity
    return {
        "countries": sorted(refdata.countries().values(), key=lambda c: c["name"]),
        "currencies": sorted(refdata.currencies().values(), key=lambda c: c["id"]),
        "vat_rates": sorted(refdata.vat_rates().values(), key=lambda v: v["name"]),
        "locales": refdata.locales(),
        "vat_treatments": list(refdata.VAT_TREATMENTS.values()),
        # UN/ECE Rec 20 unit codes (e-invoice BT-130); the item form's
        # dropdown - full list, name order (native type-ahead)
        "units": sorted(refdata.units().values(), key=lambda u: u["name"].lower()),
        # weakest layer of the invoice-form prefill chain (text preset
        # beats these); resolved for the user's invoice locale
        "prose_defaults": prose_defaults(user.locale_invoices or "en"),
        "prose_defaults_by_language": {
            lang: prose_defaults(lang) for lang in catalog_languages()
        },
        # placeholder names per prose pipeline - derived from the
        # substitution code (single source), rendered into the form hints
        # by the frontend
        "placeholders": {
            "invoice": list(PROSE_PLACEHOLDERS),
            "reminder": list(REMINDER_PLACEHOLDERS),
        },
        "number_generators": NumberGeneratorSchema(many=True).dump(
            available_to(NUMBER_GENERATORS, user)
        ),
        "invoice_templates": InvoiceTemplateSchema(many=True).dump(
            available_to(INVOICE_TEMPLATES, user)
        ),
    }
