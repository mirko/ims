"""HTML/CSS invoice template rendered with WeasyPrint - the first HTML
template and the QA target for the HTML render pipeline, feature-par
with latex_gbrief2 (THE reference template) and visually its sibling:
centered small-caps letterhead, right-hand info column, fold marks.

The engine mechanics (escaping, environment, the html_to_pdf seam,
PDF/A-3b gating) live in .._html.HtmlTemplateBase; see its docstring
and TEMPLATES.md. Language-neutral: every fixed string comes from the
context's `labels` catalog entries, so there is NO `languages` feature
bound (gbrief2 is limited to de/en by its class text sets)."""

from pathlib import Path

from ...renderers import html_to_pdf  # noqa: F401  (tests monkeypatch this name)
from .._html import HtmlTemplateBase

HERE = Path(__file__).parent


class HtmlDin5008(HtmlTemplateBase):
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
    resource_dir = HERE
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
