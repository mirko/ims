"""HTML/CSS invoice template "Nova" - same full feature set as
latex_gbrief2/html5008, deliberately different design language: instead
of classic correspondence (centered letterhead, info column), it leads
with what the reader needs - a document-facts panel beside the address
window and a prominent total - carries one restrained accent color, and
moves the sender's contact/bank/tax-id data into a three-column footer
strip repeated on every page. Window-envelope metrics (return address +
recipient position) match html5008's proven values.

Engine mechanics in .._html.HtmlTemplateBase. Language-neutral: all
fixed wording comes from the context's `labels` catalog."""

from pathlib import Path

from ...renderers import html_to_pdf  # noqa: F401  (tests monkeypatch this name)
from .._html import HtmlTemplateBase

HERE = Path(__file__).parent


class HtmlNova(HtmlTemplateBase):
    id = "htmlnova"
    version = "0.1"
    name = "HTML Nova (modern A4)"
    desc = (
        "Modern invoice design rendered from HTML/CSS via WeasyPrint: "
        "facts panel and prominent total, accent color, per-page footer "
        "strip with contact/bank/tax-id, window-envelope compatible. "
        "Items, multiple VAT rates, all treatments, cancellations, "
        "drafts with watermark, e-invoice PDF/A-3b output. "
        "Language-neutral."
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
