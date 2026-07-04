from datetime import date, datetime
from decimal import Decimal

import pytest

from ims.models import Client, Invoice, InvoiceItem, User
from ims.plugins import load_builtin_plugins, INVOICE_TEMPLATES
from ims.plugins.renderers import escape_latex
from ims.services.issuing import build_render_context, resolve_issuer_tax_ids


@pytest.fixture
def render_context():
    load_builtin_plugins()
    user = User(
        username="alice",
        password_hash="x",
        name="Mustermann & Söhne",  # & must be escaped
        entity=0,
        street="Musterweg",
        house_nr="1",
        zip_code="12345",
        city="Berlin",
        country_id="DE",
        currency="EUR",
        locale_invoices="de_DE",
        tax_number="12/345/67890",
    )
    client = Client(
        name="100% Fancy GmbH",  # % must be escaped
        entity=0,
        street="Industriestr.",
        house_nr="42",
        zip_code="54321",
        city="Hamburg",
        country_id="DE",
    )
    invoice = Invoice(
        template_id="bc70dee1",
        vat_treatment="standard",
        number="26-00001",
        amount=Decimal("1050.00"),
        salutation="Sehr geehrte Damen und Herren,",
        body="erste Zeile\nzweite Zeile mit 10$",
        footer="Zahlbar sofort.",
        valediction="MfG",
        signature="Mustermann & Söhne",
        date_issued=datetime(2026, 7, 4),
        date_service_start=date(2026, 6, 1),
        date_service_end=date(2026, 6, 30),
        draft=False,
        items=[
            InvoiceItem(pos=1, desc="Beratung", amount=Decimal("1000.00"), vat_perc=Decimal("19.00")),
            InvoiceItem(pos=2, desc="Hosting_extra", amount=Decimal("50.00"), vat_perc=Decimal("7.00")),
        ],
    )
    tax_ids = resolve_issuer_tax_ids(user, client, invoice)
    return build_render_context(user, client, invoice, date(2026, 1, 1), tax_ids)


def test_escape_latex():
    assert escape_latex("100% & more_fun") == r"100\% \& more\_fun"
    assert escape_latex("a\nb") == "a~\\\\b"


def test_gbrief_source_renders(render_context, monkeypatch):
    import ims.plugins.invoice_templates.latex_gbrief as gbrief

    monkeypatch.setattr(gbrief, "latex_to_pdf", lambda source, resource_dir=None: b"%PDF-fake")
    source, final = INVOICE_TEMPLATES["bc70dee1"].render(render_context)

    assert final == b"%PDF-fake"
    assert r"\VAR{" not in source and r"\BLOCK{" not in source
    # user content is escaped
    assert r"Mustermann \& Söhne" in source
    assert r"100\% Fancy GmbH" in source
    assert r"Hosting\_extra" in source
    assert "zweite Zeile mit 10\\$" in source
    # newline in body became a LaTeX line break
    assert "erste Zeile~\\\\zweite Zeile" in source
    # Babel formatting with the invoice locale (de_DE)
    assert "4. Juli 2026" in source
    # full-month service period collapses to the month name (gen1 rule)
    assert "Juni 2026" in source
    # both VAT groups are stated
    assert r"zzgl. 19\% Umsatzsteuer" in source or "zzgl. 19" in source
    assert "190,00" in source  # de_DE decimal formatting
    assert "3,50" in source
    assert "1.243,50" in source  # gross total, German grouping
    # the issuer's tax identifier is mandatory on every invoice
    assert "Steuernummer: 12/345/67890" in source


def test_gbrief_draft_watermark(render_context, monkeypatch):
    import ims.plugins.invoice_templates.latex_gbrief as gbrief

    monkeypatch.setattr(gbrief, "latex_to_pdf", lambda source, resource_dir=None: b"")
    render_context["invoice"]["draft"] = True
    source, _ = INVOICE_TEMPLATES["bc70dee1"].render(render_context)
    assert r"\SetWatermarkText{DRAFT}" in source

    render_context["invoice"]["draft"] = False
    source, _ = INVOICE_TEMPLATES["bc70dee1"].render(render_context)
    assert "draftwatermark" not in source


def test_gbrief_cancellation_subject(render_context, monkeypatch):
    import ims.plugins.invoice_templates.latex_gbrief as gbrief

    monkeypatch.setattr(gbrief, "latex_to_pdf", lambda source, resource_dir=None: b"")
    render_context["invoice"]["cancels"] = {"number": "26-00001"}
    source, _ = INVOICE_TEMPLATES["bc70dee1"].render(render_context)
    assert "Stornorechnung" in source
