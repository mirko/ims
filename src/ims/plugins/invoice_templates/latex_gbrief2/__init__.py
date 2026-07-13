from pathlib import Path

from ...renderers import latex_to_pdf  # noqa: F401  (tests monkeypatch this name)
from .._latex import LatexTemplateBase

HERE = Path(__file__).parent

# languages this template declares: the babel mapping itself is
# LaTeX-generic (renderers.LATEX_BABEL_LANGUAGES); what is g-brief-specific
# is which of them the CLASS ships text sets for
SUPPORTED_LANGUAGES = ["de", "en"]


class LatexGBrief2(LatexTemplateBase):
    id = "gbrief2"
    version = "0.2"
    name = "LaTeX G-Brief2 (DIN-A4)"
    desc = (
        "Letter-style invoice based on a customized LaTeX g-brief2 class: "
        "letterhead with sender/tax-id/bank columns, items, multiple VAT "
        "rates, all treatments, cancellations, drafts with watermark."
    )
    resource_dir = HERE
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
        # output is PDF/A-3b (pdfx) - the container property e-invoice
        # embedding requires; gate for user.einvoice
        "pdfa3": True,
        "cancellation": True,
        "footer": True,
        "reminders": True,
    }
