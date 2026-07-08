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


class LatexGBrief:
    id = "bc70dee1"
    version = "0.2"
    name = "LaTeX g-brief (legacy)"
    desc = (
        "Letter-style invoice based on the LaTeX g-brief class: items, "
        "multiple VAT rates, explicit no-VAT, cancellations, drafts with "
        "watermark."
    )
    output_mime = "application/pdf"
    # superseded by latex_gbrief2 (the reference template); kept so
    # existing invoices keep their template metadata, hidden for new ones
    deprecated = True
    features = {
        "preview": True,
        # bounded by the g-brief class's own text sets; the pipeline
        # refuses other invoice locales
        "languages": SUPPORTED_LANGUAGES,
        # which VAT treatments this template can render correctly,
        # including their mandatory notices and tax-ID lines
        "vat_treatments": ["standard", "small_business", "exempt", "reverse_charge", "non_taxable_abroad"],
        # renders the per-rate breakdown required when items carry
        # different VAT rates (§ 14 Abs. 4 Nr. 7 UStG)
        "vat_breakdown_multi_rate": True,
        "salutation": True,
        "body": True,
        "items": {"pos": False, "desc": True, "amount": True, "vat": True},
        "multi_page": True,
        "cancellation": True,
        "footer": True,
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
