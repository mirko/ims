"""HTML template plugin (html5008): real WeasyPrint compiles.

The conformance suite (test_template_conformance.py) already verifies
the CONTENT of the rendered source against the declared features - with
the PDF step monkeypatched away. This file covers the pipeline the
monkeypatch skips: WeasyPrint actually producing a PDF, the PDF/A-3b
variant gating (einvoice on, draft off), and pikepdf post-processing
tolerance (the e-invoice XML embed rewrites the file). Skipped when
WeasyPrint (or its pango stack) is unavailable."""

import io
from datetime import date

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


def _walk(box):
    yield box
    for child in getattr(box, "children", None) or []:
        yield from _walk(child)


def _facts_rows(source):
    """{caption: (caption box, value box)} of Nova's facts panel, from
    WeasyPrint's real layout (first page)."""
    doc = weasyprint.HTML(string=source).render()
    rows = {}
    for box in _walk(doc.pages[0]._page_box):
        el = getattr(box, "element", None)
        if el is not None and el.get("class") == "row" and type(box).__name__ == "FlexBox":
            cap, val = box.children
            rows["".join(cap.element.itertext()).strip()] = (cap, val)
    return rows


def _lines(box):
    return sorted((b for b in _walk(box) if type(b).__name__ == "LineBox"),
                  key=lambda line: line.position_y)


@pytest.mark.parametrize("start, end, expected_lines", [
    (date(2026, 6, 1), date(2026, 6, 30), ["Juni 2026"]),
    (date(2026, 9, 1), date(2026, 12, 31), ["September 2026 -", "Dezember 2026"]),
    (date(2026, 9, 3), date(2026, 12, 17), ["03.09.2026 -", "17.12.2026"]),
])
def test_nova_facts_stay_beside_their_captions(start, end, expected_lines):
    """Nova's facts panel: a long service period (month names, exact
    ranges) wraps instead of running over its caption, breaking ONLY
    between "from" and "to"; caption and value share one baseline (top
    alignment left the small caption visibly higher)."""
    ctx = _context()
    ctx["invoice"]["date_service_start"], ctx["invoice"]["date_service_end"] = start, end
    source, _ = HtmlNova().render(ctx)
    rows = _facts_rows(source)
    assert len(rows) == 3
    for caption, (cap, val) in rows.items():
        assert val.position_x >= cap.position_x + cap.margin_width() - 0.01, caption
        first_cap, first_val = _lines(cap)[0], _lines(val)[0]
        assert abs((first_cap.position_y + first_cap.baseline)
                   - (first_val.position_y + first_val.baseline)) < 0.01, caption
    _, period = rows[document_string("doc_label.service_period", "de")]
    texts = ["".join(t.text for t in _walk(line) if type(t).__name__ == "TextBox").replace("\xa0", " ").strip()
             for line in _lines(period)]
    assert texts == expected_lines


def _text_boxes(box, ancestors=()):
    """(TextBox, its ancestors) pairs, depth-first."""
    if type(box).__name__ == "TextBox":
        yield box, ancestors
    for child in getattr(box, "children", None) or []:
        yield from _text_boxes(child, ancestors + (box,))


@pytest.mark.parametrize("template", HTML_TEMPLATES, ids=lambda t: t.id)
def test_layout_markup_sizes_and_centers(template):
    """Real WeasyPrint layout: [x]{.large}/[x]{.small} scale the font by
    the LaTeX \\large/\\small ratios at 11pt, and ->x<- puts the text in
    the middle of the full prose width, on a line of its own."""
    ctx = _context()
    ctx["invoice"]["body"] = ("DAVORM\n->MITTEM<-\n"
                              "NORMALM [GROSSM]{.large} [KLEINM]{.small}")
    source, _ = template().render(ctx)
    page = weasyprint.HTML(string=source).render().pages[0]._page_box
    found = {t.text.strip(): (t, anc) for t, anc in _text_boxes(page)
             if t.text.strip() in ("DAVORM", "MITTEM", "NORMALM", "GROSSM", "KLEINM")}
    assert len(found) == 5

    def size(word):
        return found[word][0].style["font_size"]

    assert size("GROSSM") / size("NORMALM") == pytest.approx(1.1)
    assert size("KLEINM") / size("NORMALM") == pytest.approx(0.9)

    mitte, ancestors = found["MITTEM"]
    # the prose container: the nearest block box around the line
    container = next(b for b in reversed(ancestors)
                     if type(b).__name__ == "BlockBox")
    left = container.content_box_x()
    middle = mitte.position_x + mitte.margin_width() / 2
    assert middle == pytest.approx(left + container.width / 2, abs=0.5)
    # a line of its own, between its neighbours
    davor, normal = found["DAVORM"][0], found["NORMALM"][0]
    assert davor.position_y < mitte.position_y < normal.position_y
    assert davor.position_x == pytest.approx(left)
