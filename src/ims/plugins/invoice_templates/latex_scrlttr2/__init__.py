from pathlib import Path

from ...renderers import LATEX_BABEL_LANGUAGES, latex_to_pdf  # noqa: F401  (tests monkeypatch latex_to_pdf)
from .._latex import LatexTemplateBase

HERE = Path(__file__).parent


class LatexScrlttr2(LatexTemplateBase):
    """Invoice letter on KOMA-Script's scrlttr2 - the maintained,
    DIN-5008-conformant successor of the g-brief generation. No class
    fork needed: scrlttr2 is built for customization (komavars, babel
    localization incl. the predefined `invoice` reference field), so the
    template configures rather than patches it. Language support is
    bounded only by our babel mapping, not by the class."""

    id = "scrlttr2"
    version = "0.1"
    name = "LaTeX scrlttr2 (KOMA, DIN 5008)"
    resource_dir = HERE
    desc = (
        "Modern DIN 5008 business letter (KOMA-Script scrlttr2): items, "
        "multiple VAT rates, all treatments, cancellations, drafts with "
        "watermark."
    )
    output_mime = "application/pdf"
    features = {
        "preview": True,
        "vat_treatments": ["standard", "small_business", "exempt", "reverse_charge", "non_taxable_abroad"],
        "vat_breakdown_multi_rate": True,
        # scrlttr2/babel are language-agnostic; the shared babel mapping
        # is the only bound
        "languages": sorted(LATEX_BABEL_LANGUAGES),
        "salutation": True,
        "body": True,
        "items": {"pos": False, "desc": True, "amount": True, "vat": True},
        "multi_page": True,
        # output is PDF/A-3b (pdfx) - the container property e-invoice
        # embedding requires; gate for user.einvoice
        "pdfa3": True,
        "cancellation": True,
        "footer": True,
    }
