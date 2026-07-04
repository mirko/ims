from pathlib import Path

from jinja2 import Environment, FileSystemLoader, StrictUndefined
from jinja2 import TemplateError as JinjaTemplateError

from ... import PluginError
from ...renderers import escape_latex, latex_to_pdf
from .._context import formatted_context

HERE = Path(__file__).parent

# Jinja2 with LaTeX-safe delimiters (\VAR{...}, \BLOCK{...}) so template
# syntax cannot collide with LaTeX markup. Replaces gen1's Cheetah.
_env = Environment(
    loader=FileSystemLoader(HERE),
    block_start_string=r"\BLOCK{",
    block_end_string="}",
    variable_start_string=r"\VAR{",
    variable_end_string="}",
    comment_start_string=r"\COMMENT{",
    comment_end_string="}",
    trim_blocks=True,
    autoescape=False,
    undefined=StrictUndefined,
)


# invoice-locale language -> g-brief class option (the class ships text
# sets for these); the declared features["languages"] below is exactly
# this map's key set - the achievable languages are bounded by the class
GBRIEF_LANGUAGES = {"de": "ngerman", "en": "english"}


class LatexGBrief:
    id = "bc70dee1"
    version = "0.2"
    name = "LaTeX G-Brief (letter style, de/en)"
    desc = (
        "Letter-style invoice based on the LaTeX g-brief class: items, "
        "multiple VAT rates, explicit no-VAT, cancellations, drafts with "
        "watermark."
    )
    output_mime = "application/pdf"
    features = {
        "preview": True,
        # bounded by the g-brief class's own text sets (GBRIEF_LANGUAGES);
        # the pipeline refuses other invoice locales
        "languages": sorted(GBRIEF_LANGUAGES),
        # which VAT treatments this template can render correctly,
        # including their mandatory notices and tax-ID lines
        "vat_treatments": ["standard", "small_business", "exempt", "reverse_charge"],
        # renders the per-rate breakdown required when items carry
        # different VAT rates (§ 14 Abs. 4 Nr. 7 UStG)
        "vat_breakdown_multi_rate": True,
        "salutation": True,
        "body": True,
        "items": {"pos": True, "desc": True, "amount": True, "vat": True},
        "multi_page": True,
        "cancellation": True,
        "footer": True,
        "defaults": {
            "salutation": {
                "en": [
                    "To whom it may concern,",
                    "Dear Mr. ::client_name::,",
                    "Dear Mrs. ::client_name::,",
                ],
                "de": [
                    "Sehr geehrte Damen und Herren der Firma ::client_name-full::,",
                    "Sehr geehrter Herr ::client_name::,",
                    "Sehr geehrte Frau ::client_name::,",
                ],
            },
            "body": {
                "en": ["I hereby allow myself to charge for the following services:"],
                "de": ["Hiermit erlaube ich mir folgende Posten in Rechnung zu stellen:"],
            },
            "footer": {
                "en": [
                    "Please wire the stated amount within one week to the bank "
                    "account mentioned below."
                ],
                "de": [
                    "Bitte überweisen Sie den genannten Gesamtbetrag binnen einer "
                    "Woche auf unten stehendes Konto."
                ],
            },
            "valediction": {
                "en": ["Best Regards"],
                "de": ["Mit Dank und freundlichen Grüßen verbleibend"],
            },
            "signature": "::user_name-full::",
        },
    }

    def render(self, ctx: dict) -> tuple[str, bytes]:
        prepared = formatted_context(ctx, escape=escape_latex)
        locale = ctx["invoice"]["user"]["locale_invoices"] or "en"
        language = locale.replace("-", "_").split("_")[0]
        prepared["invoice"]["latex_language"] = GBRIEF_LANGUAGES.get(
            language, "english"
        )
        try:
            source = _env.get_template("template.tex").render(**prepared)
        except JinjaTemplateError as exc:
            raise PluginError(f"Template rendering failed: {exc}") from exc
        return source, latex_to_pdf(source, resource_dir=HERE)
