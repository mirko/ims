"""HTML/CSS invoice template rendered with WeasyPrint - the reference
for HTML-based template plugins and the QA target for the HTML render
pipeline, feature-par with latex_gbrief2 (THE reference template).

Deliberate differences from the LaTeX plugins:

- Standard Jinja2 delimiters ({{ }}/{% %}) - HTML has no syntax
  collision with them, so the LaTeX-safe \\VAR/\\BLOCK forms are not
  needed.
- The context is escaped with html.escape (the render contract:
  templates receive PRE-escaped values and escape nothing themselves);
  the environment therefore runs WITHOUT autoescape - double-escaping
  would print entities.
- Language-neutral: every fixed string comes from the context's
  `labels` catalog entries, so there is NO `languages` feature bound -
  any invoice locale renders (gbrief2 is bounded to de/en by its class
  text sets).
- PDF/A-3b comes from WeasyPrint's `pdf_variant` instead of pdfx,
  gated on the same `invoice.einvoice and not draft` condition; the
  XRechnung XML is embedded afterwards by services/einvoice.py exactly
  as for LaTeX output.
"""

from html import escape as _html_escape
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, StrictUndefined
from jinja2 import TemplateError as JinjaTemplateError

from ... import PluginError
from ...renderers import html_to_pdf  # noqa: F401  (tests monkeypatch this name)
from .._context import formatted_context

HERE = Path(__file__).parent


def escape_html(value: str) -> str:
    return _html_escape(str(value), quote=True)


def _nl2br(value: str) -> str:
    """Prose fields carry newlines; the values are already escaped, so
    inserting markup here is safe."""
    return (value or "").replace("\n", "<br>\n")


def _environment() -> Environment:
    env = Environment(
        loader=FileSystemLoader(HERE),
        trim_blocks=True,
        lstrip_blocks=True,
        # the context arrives escaped (render contract); autoescape on
        # top of that would double-escape into visible entities
        autoescape=False,
        undefined=StrictUndefined,
    )
    env.filters["nl2br"] = _nl2br
    return env


def _compile(source: str, pdf_variant: str | None):
    # resolved through the module namespace so tests can monkeypatch
    # `html_din5008.html_to_pdf` (mirrors the latex_to_pdf seam)
    import sys

    module = sys.modules[__name__]
    compile_fn = getattr(module, "html_to_pdf")
    return compile_fn(source, pdf_variant=pdf_variant)


class HtmlDin5008:
    id = "html5008"
    version = "0.1"
    name = "HTML letter (DIN 5008)"
    desc = (
        "Letter-style invoice rendered from HTML/CSS via WeasyPrint: "
        "letterhead with sender/contact/bank/tax-id column, items, "
        "multiple VAT rates, all treatments, cancellations, drafts with "
        "watermark, e-invoice PDF/A-3b output. Language-neutral; the "
        "reference for HTML template plugins."
    )
    output_mime = "application/pdf"
    features = {
        "preview": True,
        # NO "languages" key: all fixed wording comes from the context's
        # localized labels, so any invoice locale renders correctly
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
        # WeasyPrint's pdf_variant="pdf/a-3b" - the container property
        # e-invoice embedding requires; gate for user.einvoice
        "pdfa3": True,
        "cancellation": True,
        "footer": True,
        "reminders": True,
    }

    def render(self, ctx: dict) -> tuple[str, bytes]:
        prepared = formatted_context(ctx, escape=escape_html)
        inv = prepared["invoice"]
        # same gating as the LaTeX templates: previews (drafts) skip the
        # PDF/A-3 conformance work, issued e-invoices always carry it
        variant = "pdf/a-3b" if (inv["einvoice"] and not inv["draft"]) else None
        try:
            source = _environment().get_template("template.html").render(**prepared)
        except JinjaTemplateError as exc:
            raise PluginError(f"Template rendering failed: {exc}") from exc
        return source, _compile(source, variant)

    def render_reminder(self, ctx: dict) -> tuple[str, bytes]:
        """Payment-reminder letter (reminder.html); context arrives
        pre-substituted and unescaped - escape here like render()."""
        notice = dict(ctx["notice"])
        for key in ("name", "re_line", "salutation", "body", "valediction",
                    "signature"):
            notice[key] = escape_html(str(notice.get(key) or ""))
        notice["labels"] = {k: escape_html(v) for k, v in notice["labels"].items()}
        for party in ("user", "client"):
            notice[party] = {
                k: (escape_html(str(v)) if isinstance(v, str) else v)
                for k, v in notice[party].items()
            }
        try:
            source = _environment().get_template("reminder.html").render(notice=notice)
        except JinjaTemplateError as exc:
            raise PluginError(f"Template rendering failed: {exc}") from exc
        return source, _compile(source, None)
