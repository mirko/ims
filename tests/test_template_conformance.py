"""Capability conformance: every registered template's DECLARED features
must match what its rendering actually does. The pipeline enforces some
flags at issue time (languages, vat_treatments, items, multi-rate); this
suite verifies the declarations themselves are honest, so the enforcement
never lets an invoice through that the template then renders incompletely.

latex_gbrief2 is the REFERENCE template (decision 2026-07-08): it must
support the full current feature set; regressions there fail loudest."""

import importlib
import re
from datetime import date, datetime
from decimal import Decimal

import pytest
from babel.dates import format_date

from ims.l10n import document_string
from ims.models import Client, Invoice, InvoiceItem, User
from ims.plugins import INVOICE_TEMPLATES, load_builtin_plugins
from ims.services.issuing import build_render_context, resolve_tax_ids


def _render_source(template, ctx, monkeypatch):
    """Render and return the SOURCE, monkeypatching the PDF step away for
    LaTeX templates (conformance is about content, compile tests cover
    the toolchain)."""
    module = importlib.import_module(type(template).__module__)
    if hasattr(module, "latex_to_pdf"):
        monkeypatch.setattr(module, "latex_to_pdf", lambda s, resource_dir=None: b"")
    if hasattr(module, "html_to_pdf"):
        monkeypatch.setattr(module, "html_to_pdf", lambda s, pdf_variant=None: b"")
    source, _ = template.render(ctx)
    return source


def _context(*, treatment="standard", items=(), draft=False, cancels=None,
             item_headers=None, client_country="DE", client_vat=None):
    load_builtin_plugins()
    user = User(
        username="a", password_hash="x", name="Max Mustermann", entity=0,
        street="Weg", house_nr="1", zip_code="1", city="B", country_id="DE",
        currency="EUR", locale_invoices="de_DE",
        tax_number="12/345/67890", vat_id="DE123456789",
    )
    client = Client(
        name="ACME Corp", entity=0, street="S", house_nr="2", zip_code="2",
        city="H", country_id=client_country, vat_id=client_vat,
    )
    invoice = Invoice(
        template_id="x", vat_treatment=treatment, number="26-00042",
        amount=Decimal("100.00"),
        vat_perc=None if (items or treatment in ("small_business", "exempt",
                                                 "reverse_charge",
                                                 "non_taxable_abroad"))
        else Decimal("19.00"),
        salutation="GRUSSFORMEL-MARKER,", body="RUMPF-MARKER Text.",
        footer="FUSS-MARKER Text.", valediction="MfG", signature="Max",
        payment_terms="ZAHLUNGSZIEL-MARKER bis 20.07.2026.",
        date_issued=datetime(2026, 7, 8), date_service_start=date(2026, 6, 1),
        date_service_end=date(2026, 6, 30), draft=draft,
        item_headers=item_headers,
        # item tuples: (desc, unit amount, vat_perc[, quantity])
        items=[InvoiceItem(pos=i + 1, desc=t[0], amount=t[1], vat_perc=t[2],
                           quantity=t[3] if len(t) > 3 else None)
               for i, t in enumerate(items)],
    )
    ctx = build_render_context(
        user, client, invoice, date(2026, 1, 1),
        resolve_tax_ids(user, client, invoice),
    )
    if cancels:
        ctx["invoice"]["cancels"] = cancels
    return ctx


def _templates():
    load_builtin_plugins()
    return sorted(INVOICE_TEMPLATES.values(), key=lambda t: t.id)


@pytest.mark.parametrize("template", _templates(), ids=lambda t: t.id)
def test_prose_capabilities_render(template, monkeypatch):
    ctx = _context()
    source = _render_source(template, ctx, monkeypatch)
    f = template.features
    for flag, marker in (("salutation", "GRUSSFORMEL-MARKER"),
                         ("body", "RUMPF-MARKER"),
                         ("footer", "FUSS-MARKER")):
        if f.get(flag):
            assert marker in source, f"{template.id} declares {flag} but drops it"
    # payment terms are part of the current feature set - the reference
    # contract expects every template to print the resolved line
    assert "ZAHLUNGSZIEL-MARKER" in source, f"{template.id} drops payment_terms"


@pytest.mark.parametrize("template", _templates(), ids=lambda t: t.id)
def test_items_capability_renders(template, monkeypatch):
    f = template.features
    if not f.get("items"):
        pytest.skip("template declares no item support")
    ctx = _context(items=(("POSTEN-EINS", Decimal("50.00"), Decimal("19.00")),
                          ("POSTEN-ZWEI", Decimal("30.00"), Decimal("7.00"))))
    source = _render_source(template, ctx, monkeypatch)
    assert "POSTEN-EINS" in source and "POSTEN-ZWEI" in source
    if f.get("vat_breakdown_multi_rate"):
        # both rates appear as distinct group labels
        assert source.count("zzgl.") >= 2, (
            f"{template.id} declares multi-rate breakdown but does not "
            "render both groups")


@pytest.mark.parametrize("template", _templates(), ids=lambda t: t.id)
def test_items_render_quantities(template, monkeypatch):
    """With quantities, an item line shows "<qty>x <desc>" and the LINE
    total (unit price x quantity), not the unit price."""
    if not template.features.get("items"):
        pytest.skip("template declares no item support")
    ctx = _context(items=(
        ("POSTEN-EINS", Decimal("2.00"), Decimal("19.00"), Decimal("23")),
        ("POSTEN-ZWEI", Decimal("0.99"), Decimal("19.00"), Decimal("2.5")),
    ))
    assert ctx["invoice"]["with_quantities"] is True  # render-contract flag
    source = _render_source(template, ctx, monkeypatch)
    # layout is the template's business (inline "23 desc", a LaTeX
    # column "23 & desc" or an HTML column "23</td><td>desc") - required
    # is the bare count before the description (no "x" suffix: where
    # captions exist the header states the meaning; decision 2026-07-15)
    SEP = r"\s*(?:&|</td>\s*<td[^>]*>)?\s*"
    assert re.search("23" + SEP + "POSTEN-EINS", source), (
        f"{template.id} drops the quantity")
    assert "46,00" in source, f"{template.id} shows the unit price, not the line total"
    assert re.search("2,5" + SEP + "POSTEN-ZWEI", source), (
        f"{template.id} mangles fractional quantities")
    assert "2,48" in source  # per-line rounding of 2.5 x 0.99


@pytest.mark.parametrize("template", _templates(), ids=lambda t: t.id)
def test_item_headers_render_as_header_row(template, monkeypatch):
    """Frozen column captions print above the items when set; without
    captions no stray header appears."""
    if not template.features.get("items"):
        pytest.skip("template declares no item support")
    items = (("POSTEN-EINS", Decimal("50.00"), Decimal("19.00")),)
    source = _render_source(template, _context(
        items=items,
        item_headers={"desc": "SPALTE-LEISTUNG"},
    ), monkeypatch)
    assert "SPALTE-LEISTUNG" in source, (
        f"{template.id} drops the item-table captions")
    # the amount column captions itself: line totals in quantity mode
    # ("Summe"), plain prices otherwise ("Preis") - never user text
    price_label = document_string("doc_label.column_price", "de")
    assert price_label in source, (
        f"{template.id} drops the static amount caption")
    qty_source = _render_source(template, _context(
        items=(("POSTEN-EINS", Decimal("50.00"), Decimal("19.00"), Decimal("2")),),
        item_headers={"quantity": "SPALTE-MENGE", "desc": "SPALTE-LEISTUNG"},
    ), monkeypatch)
    assert document_string("doc_label.column_sum", "de") in qty_source, (
        f"{template.id} mislabels the line-total column")
    source = _render_source(template, _context(items=items), monkeypatch)
    assert "SPALTE" not in source
    assert price_label not in source  # no header row without captions


@pytest.mark.parametrize("template", _templates(), ids=lambda t: t.id)
def test_cancellations_suppress_item_lines_keep_vat(template, monkeypatch):
    """Cancellations print no item lines and no header row (the reference
    to the original imports the detail, § 31 Abs. 5 UStDV) - but the
    per-rate VAT breakdown and total must stay (§ 17 correction)."""
    if not template.features.get("items"):
        pytest.skip("template declares no item support")
    ctx = _context(
        items=(("POSTEN-EINS", Decimal("100.00"), Decimal("19.00")),
               ("POSTEN-ZWEI", Decimal("50.00"), Decimal("7.00"))),
        cancels={"number": "26-00001", "date_issued": datetime(2026, 6, 1)},
    )
    source = _render_source(template, ctx, monkeypatch)
    assert "POSTEN-EINS" not in source and "POSTEN-ZWEI" not in source, (
        f"{template.id} lists item lines on a cancellation")
    vat_label = document_string("doc_label.vat_added", "de")
    for perc, amount in (("19", "19,00"), ("7", "3,50")):
        assert vat_label.format(perc=perc).split()[0] in source
        assert amount in source, (
            f"{template.id}: cancellation drops the {perc}% VAT correction")


@pytest.mark.parametrize("template", _templates(), ids=lambda t: t.id)
def test_cancellation_capability_renders_reference(template, monkeypatch):
    if not template.features.get("cancellation"):
        pytest.skip("template declares no cancellation support")
    ctx = _context(cancels={"number": "26-00001",
                            "date_issued": datetime(2026, 6, 1)})
    source = _render_source(template, ctx, monkeypatch)
    expected = document_string("doc_label.cancellation", "de").format(
        number="26-00001",
        date=format_date(datetime(2026, 6, 1), format="medium", locale="de_DE"),
    )
    assert expected in source, (
        f"{template.id} declares cancellation support but does not print "
        "the formatted reference label (legally required, VAT.md § 6)")


@pytest.mark.parametrize("template", _templates(), ids=lambda t: t.id)
def test_preview_capability_marks_drafts(template, monkeypatch):
    if not template.features.get("preview"):
        pytest.skip("template declares no preview support")
    marker = document_string("doc_label.draft", "de")
    source = _render_source(template, _context(draft=True), monkeypatch)
    assert marker in source, (
        f"{template.id} declares preview but a draft renders without a "
        "visible draft marker")
    source = _render_source(template, _context(draft=False), monkeypatch)
    assert marker not in source


@pytest.mark.parametrize("template", _templates(), ids=lambda t: t.id)
def test_declared_treatments_render_their_notices(template, monkeypatch):
    f = template.features
    for treatment in f.get("vat_treatments", ()):
        kwargs = {"treatment": treatment}
        if treatment == "reverse_charge":
            kwargs.update(client_country="FR", client_vat="FR40303265045")
        ctx = _context(**kwargs)
        source = _render_source(template, ctx, monkeypatch)
        notice = document_string(f"vat_notice.{treatment}", "de")
        if notice:
            # compare against the raw notice's distinctive start; escaping
            # may alter special characters further in
            assert notice.split()[0] in source, (
                f"{template.id} declares {treatment} but drops its notice")
        if treatment == "reverse_charge":
            assert "FR40303265045" in source, (
                f"{template.id}: reverse charge without the customer's "
                "VAT id (required pair, § 14a)")
        # structured context entries ({kind, label, value}) must never
        # leak as raw dicts - a bare \VAR{...customer_tax_id} once put
        # Python syntax (and pdflatex-breaking underscores) on the letter
        assert "'kind'" not in source, (
            f"{template.id} renders a structured tax-id entry as a dict")


@pytest.mark.parametrize("template", _templates(), ids=lambda t: t.id)
def test_prose_inline_formatting_renders(template, monkeypatch):
    """**bold**, *italic*, ++underline++, `mono`, the two sizes and a
    centered line arrive as ENGINE markup (LaTeX \\textbf/\\emph/
    \\underline/\\large/\\centering, HTML strong/em/u/styled spans,
    plain text bare words) - raw markers must never print on a document."""
    if not template.features.get("body"):
        pytest.skip("template prints no body prose")
    ctx = _context()
    ctx["invoice"]["body"] = ("**FETTM** *KURSIVM* ++UNTERM++ `MONOM` "
                              "[GROSSM]{.large} [KLEINM]{.small}\n->MITTEM<-")
    source = _render_source(template, ctx, monkeypatch)
    module = importlib.import_module(type(template).__module__)
    if hasattr(module, "latex_to_pdf"):
        assert "\\textbf{FETTM}" in source
        assert "\\emph{KURSIVM}" in source
        assert "\\underline{UNTERM}" in source
        assert "\\texttt{MONOM}" in source
        assert "{\\large GROSSM}" in source
        assert "{\\small KLEINM}" in source
        assert "{\\centering MITTEM}" in source
    elif hasattr(module, "html_to_pdf"):
        assert "<strong>FETTM</strong>" in source
        assert "<em>KURSIVM</em>" in source
        assert "<u>UNTERM</u>" in source
        assert "<code>MONOM</code>" in source
        assert '<span style="font-size: 1.1em">GROSSM</span>' in source
        assert '<span style="font-size: 0.9em">KLEINM</span>' in source
        assert "text-align: center\">MITTEM</span>" in source
    else:
        assert all(w in source for w in (
            "FETTM", "KURSIVM", "UNTERM", "MONOM", "GROSSM", "KLEINM", "MITTEM"))
    # arrows also in their escaped forms (HTML entities, LaTeX commands)
    for marker in ("**", "++", "{.large}", "{.small}", "->", "<-",
                   "-&gt;", "&lt;-", "-\\textgreater", "\\textless{}-"):
        assert marker not in source, (
            f"{template.id} leaks the raw formatting marker {marker}")


def test_service_period_is_one_string():
    """date_service is ONE pre-joined string (since 2026-07-22): single
    day -> the date; whole calendar month(s) -> named months; whole
    calendar year(s) -> bare years; anything else "start - end". The
    former length-1/2 list forced identical branching into every
    template."""
    from babel import Locale

    from ims.plugins.invoice_templates._context import _service_period

    loc = Locale.parse("de_DE")

    def f(s, e):
        return _service_period(s, e, loc)

    assert f(date(2026, 6, 3), date(2026, 6, 3)) == "03.06.2026"
    assert f(date(2026, 6, 1), date(2026, 6, 30)) == "Juni 2026"
    assert f(date(2026, 6, 1), date(2026, 8, 31)) == "Juni 2026 - August 2026"
    assert f(date(2026, 1, 1), date(2026, 12, 31)) == "2026"
    assert f(date(2025, 1, 1), date(2026, 12, 31)) == "2025 - 2026"
    assert f(date(2026, 6, 3), date(2026, 6, 17)) == "03.06.2026 - 17.06.2026"
    # not a whole unit despite touching month borders: day-exact range
    assert f(date(2026, 6, 1), date(2026, 7, 3)) == "01.06.2026 - 03.07.2026"


def test_reminder_prose_formatting_all_engines(monkeypatch):
    """Reminder letters format the same prose subset as invoices
    (salutation/body/valediction/signature; name/re_line stay plain
    headers) - raw markers must never print (gap closed 2026-07-22,
    same day the invoice-side formatting landed)."""
    notice = {
        "name": "1. Mahnung", "re_line": "zu 26-00042",
        "date_created": "15.07.2026",
        "salutation": "Sehr geehrte Damen und Herren,",
        "body": ("bitte zahlen Sie **sofort**, *spätestens* ++jetzt++: `26-00042`.\n"
                 "->[Letzte Frist]{.large}<-\n[Kleingedrucktes]{.small}"),
        "valediction": "MfG", "signature": "Max",
        "labels": {"date": "Datum", "bank": "Bank", "iban": "IBAN", "bic": "BIC"},
        "user": {
            "name_full": "Max", "street": "W", "house_nr": "1", "zip_code": "1",
            "city": "B", "country": {"id": "DE", "name": "DE"}, "email": None,
            "www": None, "phone": None, "bank_name": None, "iban": None,
            "bic": None, "locale_invoices": "de_DE",
        },
        "client": {
            "name_full": "ACME", "street": "S", "house_nr": "2",
            "zip_code": "2", "city": "H", "country": {"id": "DE", "name": "DE"},
        },
    }
    for template in _templates():
        if not template.features.get("reminders"):
            continue
        module = importlib.import_module(type(template).__module__)
        if hasattr(module, "latex_to_pdf"):
            monkeypatch.setattr(module, "latex_to_pdf",
                                lambda s, resource_dir=None: b"")
        if hasattr(module, "html_to_pdf"):
            monkeypatch.setattr(module, "html_to_pdf",
                                lambda s, pdf_variant=None: b"")
        source, _ = template.render_reminder({"notice": dict(notice)})
        if hasattr(module, "latex_to_pdf"):
            assert "\\textbf{sofort}" in source, template.id
            assert "\\underline{jetzt}" in source, template.id
            assert "\\texttt{26-00042}" in source, template.id
            assert "{\\centering {\\large Letzte Frist}}" in source, template.id
            assert "{\\small Kleingedrucktes}" in source, template.id
        elif hasattr(module, "html_to_pdf"):
            assert "<strong>sofort</strong>" in source, template.id
            assert "<u>jetzt</u>" in source, template.id
            assert "<code>26-00042</code>" in source, template.id
            assert ('text-align: center"><span style="font-size: 1.1em">'
                    "Letzte Frist</span></span>") in source, template.id
            assert ('<span style="font-size: 0.9em">Kleingedrucktes</span>'
                    in source), template.id
        else:
            assert "sofort" in source and "jetzt" in source, template.id
            assert "Letzte Frist" in source and "Kleingedrucktes" in source
        for marker in ("{.large}", "{.small}", "->", "<-",
                       "-&gt;", "&lt;-", "-\\textgreater", "\\textless{}-"):
            assert marker not in source, (template.id, marker)
        assert "**" not in source and "++" not in source, (
            f"{template.id} reminder leaks raw formatting markers")
