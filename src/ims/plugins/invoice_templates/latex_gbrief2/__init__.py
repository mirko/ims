from pathlib import Path

from jinja2 import Environment, FileSystemLoader, StrictUndefined
from jinja2 import TemplateError as JinjaTemplateError

from ... import PluginError
from ...renderers import escape_latex, latex_language, latex_to_pdf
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


# languages this template declares: the babel mapping itself is
# LaTeX-generic (renderers.LATEX_BABEL_LANGUAGES); what is g-brief-specific
# is which of them the CLASS ships text sets for
SUPPORTED_LANGUAGES = ["de", "en"]


class LatexGBrief2:
    id = "gbrief2"
    version = "0.2"
    name = "LaTeX G-Brief2 (letter style, de/en)"
    desc = (
        "Letter-style invoice based on a customized LaTeX g-brief2 class: "
        "letterhead with sender/tax-id/bank columns, items, multiple VAT "
        "rates, all treatments, cancellations, drafts with watermark."
    )
    output_mime = "application/pdf"
    features = {
        "preview": True,
        # bounded by the g-brief class's own text sets; the pipeline
        # refuses other invoice locales
        "languages": SUPPORTED_LANGUAGES,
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
        prepared["invoice"]["latex_language"] = latex_language(
            ctx["invoice"]["user"]["locale_invoices"]
        )
        try:
            source = _env.get_template("template.tex").render(**prepared)
        except JinjaTemplateError as exc:
            raise PluginError(f"Template rendering failed: {exc}") from exc
        return source, latex_to_pdf(source, resource_dir=HERE)
