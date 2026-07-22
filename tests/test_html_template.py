"""HTML template plugin (html5008): real WeasyPrint compiles.

The conformance suite (test_template_conformance.py) already verifies
the CONTENT of the rendered source against the declared features - with
the PDF step monkeypatched away. This file covers the pipeline the
monkeypatch skips: WeasyPrint actually producing a PDF, the PDF/A-3b
variant gating (einvoice on, draft off), and pikepdf post-processing
tolerance (the e-invoice XML embed rewrites the file). Skipped when
WeasyPrint (or its pango stack) is unavailable."""

import io

import pytest

weasyprint = pytest.importorskip("weasyprint")
import pikepdf  # noqa: E402

from ims.plugins.invoice_templates.html_din5008 import HtmlDin5008  # noqa: E402
from ims.plugins.invoice_templates.html_nova import HtmlNova  # noqa: E402
from ims.l10n import document_string  # noqa: E402
from ims.services import einvoice  # noqa: E402

HTML_TEMPLATES = [HtmlDin5008, HtmlNova]

from .test_template_conformance import _context  # noqa: E402


def _pdfa_id(pdf_bytes):
    """(part, conformance) from the XMP, or (None, None) for plain PDFs."""
    with pikepdf.open(io.BytesIO(pdf_bytes)) as pdf:
        with pdf.open_metadata() as meta:
            return meta.get("pdfaid:part"), meta.get("pdfaid:conformance")


@pytest.mark.parametrize("template", HTML_TEMPLATES, ids=lambda t: t.id)
def test_plain_invoice_renders_pdf(template):
    source, pdf = template().render(_context())
    assert source.startswith("<!DOCTYPE html>")
    assert pdf.startswith(b"%PDF")
    # a plain invoice does not pay the PDF/A conformance cost
    assert _pdfa_id(pdf) == (None, None)


@pytest.mark.parametrize("template", HTML_TEMPLATES, ids=lambda t: t.id)
def test_einvoice_renders_pdfa3b_and_survives_embedding(template):
    ctx = _context()
    ctx["invoice"]["einvoice"] = True
    source, pdf = template().render(ctx)
    assert _pdfa_id(pdf) == ("3", "B")
    # the issuing pipeline attaches the XRechnung XML afterwards; a
    # pdfa3-declaring template must tolerate that rewrite
    hybrid = einvoice.embed_xml(pdf, b"<CrossIndustryInvoice/>")
    with pikepdf.open(io.BytesIO(hybrid)) as p:
        assert "/AF" in p.Root
        assert p.attachments  # xrechnung.xml is attached


@pytest.mark.parametrize("template", HTML_TEMPLATES, ids=lambda t: t.id)
def test_draft_skips_pdfa_and_carries_marker(template):
    ctx = _context(draft=True)
    ctx["invoice"]["einvoice"] = True  # even for e-invoice users ...
    source, pdf = template().render(ctx)
    assert document_string("doc_label.draft", "de") in source
    # ... previews skip the conformance work (decision 2026-07-14)
    assert _pdfa_id(pdf) == (None, None)


@pytest.mark.parametrize("template", HTML_TEMPLATES, ids=lambda t: t.id)
def test_reminder_renders_pdf(template):
    notice = {
        "name": "1. Mahnung",
        "re_line": "zu Rechnung 26-00042 vom 08.07.2026",
        "date_created": "15.07.2026",
        "salutation": "Sehr geehrte Damen und Herren,",
        "body": "es ist noch offen: 119,00 EUR.\nBitte zahlen Sie **sofort**.",
        "valediction": "Mit freundlichen Grüßen",
        "signature": "Max Mustermann",
        "labels": {"date": "Datum", "bank": "Kreditinstitut",
                   "iban": "IBAN", "bic": "BIC"},
        "user": {
            "name_full": "Max Mustermann", "street": "Weg", "house_nr": "1",
            "zip_code": "1", "city": "B", "country": {"id": "DE", "name": "Deutschland"},
            "email": "max@example.org", "www": None, "phone": None,
            "bank_name": "Musterbank", "iban": "DE02...", "bic": None,
            "locale_invoices": "de_DE",
        },
        "client": {
            "name_full": "ACME Corp", "street": "S", "house_nr": "2",
            "zip_code": "2", "city": "H", "country": {"id": "DE", "name": "Deutschland"},
        },
    }
    source, pdf = template().render_reminder({"notice": notice})
    assert "1. Mahnung" in source and "26-00042" in source
    assert "<strong>sofort</strong>" in source  # inline formatting
    assert pdf.startswith(b"%PDF")
    # a dunning letter carries no tax identifiers (it is not an invoice)
    assert "USt-IdNr" not in source and "Steuernummer" not in source
