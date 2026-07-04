from pathlib import Path

from jinja2 import Environment, FileSystemLoader, StrictUndefined
from jinja2 import TemplateError as JinjaTemplateError

from ... import PluginError
from ...renderers import (
    LATEX_BABEL_LANGUAGES,
    escape_latex,
    latex_language,
    latex_to_pdf,
)
from .._context import formatted_context

HERE = Path(__file__).parent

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


class LatexScrlttr2:
    """Invoice letter on KOMA-Script's scrlttr2 - the maintained,
    DIN-5008-conformant successor of the g-brief generation. No class
    fork needed: scrlttr2 is built for customization (komavars, babel
    localization incl. the predefined `invoice` reference field), so the
    template configures rather than patches it. Language support is
    bounded only by our babel mapping, not by the class."""

    id = "scrlttr2"
    version = "0.1"
    name = "LaTeX scrlttr2 (KOMA, DIN 5008)"
    desc = (
        "Modern DIN 5008 business letter (KOMA-Script scrlttr2): items, "
        "multiple VAT rates, all treatments, cancellations, drafts with "
        "watermark."
    )
    output_mime = "application/pdf"
    features = {
        "preview": True,
        "vat_treatments": ["standard", "small_business", "exempt", "reverse_charge"],
        "vat_breakdown_multi_rate": True,
        # scrlttr2/babel are language-agnostic; the shared babel mapping
        # is the only bound
        "languages": sorted(LATEX_BABEL_LANGUAGES),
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
                    "Please wire the stated amount to the bank account "
                    "mentioned below."
                ],
                "de": [
                    "Bitte überweisen Sie den genannten Gesamtbetrag auf "
                    "unten stehendes Konto."
                ],
            },
            "valediction": {
                "en": ["Best regards"],
                "de": ["Mit freundlichen Grüßen"],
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
