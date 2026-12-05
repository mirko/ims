from datetime import date, datetime
from decimal import Decimal

import pytest

from ims.models import Client, Invoice, InvoiceItem, User
from ims.l10n import document_string
from ims.plugins import load_builtin_plugins, INVOICE_TEMPLATES
from ims.plugins.renderers import escape_latex
from ims.services.issuing import build_render_context, resolve_tax_ids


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
        template_id="gbrief2",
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
    tax_ids = resolve_tax_ids(user, client, invoice)
    return build_render_context(user, client, invoice, date(2026, 1, 1), tax_ids)


def test_escape_latex():
    assert escape_latex("100% & more_fun") == r"100\% \& more\_fun"
    assert escape_latex("a\nb") == "a~\\\\b"


def test_gbrief2_source_renders(render_context, monkeypatch):
    import ims.plugins.invoice_templates.latex_gbrief2 as gbrief

    monkeypatch.setattr(gbrief, "latex_to_pdf", lambda source, resource_dir=None: b"%PDF-fake")
    source, final = INVOICE_TEMPLATES["gbrief2"].render(render_context)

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
    assert "04.07.2026" in source
    # full-month service period collapses to the month name (gen1 rule)
    assert "Juni 2026" in source
    # both VAT groups are stated
    assert r"zzgl. 19\% Umsatzsteuer" in source or "zzgl. 19" in source
    assert "190,00" in source  # de_DE decimal formatting
    assert "3,50" in source
    assert "1.243,50" in source  # gross total, German grouping
    # the issuer's tax identifier is mandatory on every invoice
    # (gbrief2 letterhead: label and value in one line, no colon)
    assert document_string('tax_id_label.tax_number', 'de') in source
    assert "12/345/67890" in source


def test_gbrief2_draft_watermark(render_context, monkeypatch):
    # eso-pic, not draftwatermark: the latter breaks inside the g-brief
    # classes' output routine (unbalanced color group at shipout)
    import ims.plugins.invoice_templates.latex_gbrief2 as gbrief

    monkeypatch.setattr(gbrief, "latex_to_pdf", lambda source, resource_dir=None: b"")
    render_context["invoice"]["draft"] = True
    source, _ = INVOICE_TEMPLATES["gbrief2"].render(render_context)
    marker = document_string("doc_label.draft", "de")
    assert "eso-pic" in source and ("{%s}" % marker) in source

    render_context["invoice"]["draft"] = False
    source, _ = INVOICE_TEMPLATES["gbrief2"].render(render_context)
    assert "eso-pic" not in source
    assert document_string("doc_label.draft", "de") not in source


def test_gbrief2_empty_body_and_footer_leave_no_gap(render_context, monkeypatch):
    """An empty body or footer (switched off; always on cancellations)
    must not leave its line breaks behind: they printed as an extra
    empty line above the table / before the closing."""
    import ims.plugins.invoice_templates.latex_gbrief2 as gbrief

    monkeypatch.setattr(gbrief, "latex_to_pdf", lambda source, resource_dir=None: b"")
    render_context["invoice"]["body"] = ""
    render_context["invoice"]["footer"] = ""
    source, _ = INVOICE_TEMPLATES["gbrief2"].render(render_context)
    before_table = source.split(r"\begin{xltabular}")[0]
    assert not before_table.rstrip().endswith("~\\\\")
    before_end = source.split(r"\end{g-brief}")[0]
    assert not before_end.rstrip().endswith("~\\\\")


def test_gbrief2_cancellation_subject(render_context, monkeypatch):
    import ims.plugins.invoice_templates.latex_gbrief2 as gbrief

    monkeypatch.setattr(gbrief, "latex_to_pdf", lambda source, resource_dir=None: b"")
    render_context["invoice"]["cancels"] = {
        "number": "26-00001", "date_issued": datetime(2026, 6, 1),
    }
    source, _ = INVOICE_TEMPLATES["gbrief2"].render(render_context)
    # the label carries the ORIGINAL's number and date (this is the
    # legally required reference; see VAT.md rendering contract)
    from babel.dates import format_date
    expected = document_string("doc_label.cancellation", "de").format(
        number="26-00001", date=format_date(datetime(2026, 6, 1), format="medium", locale="de_DE")
    )
    assert expected in source



def test_gbrief2_renders_english_documents(render_context, monkeypatch):
    """The class option and all our fixed strings follow the invoice
    locale; English documents come out fully English."""
    import ims.plugins.invoice_templates.latex_gbrief2 as gbrief

    monkeypatch.setattr(gbrief, "latex_to_pdf", lambda source, resource_dir=None: b"")
    render_context["invoice"]["user"]["locale_invoices"] = "en_GB"
    source, _ = INVOICE_TEMPLATES["gbrief2"].render(render_context)
    assert "11pt,english]{g-brief2}" in source
    assert r"\Betreff{Invoice" in source.replace("\n", "") or "Invoice" in source
    assert "excl. 19" in source
    assert r"\textbf{Total}" in source.replace("\n", "") or "Total" in source
    assert "Service period:" in source
    assert "Gesamtbetrag" not in source and "Umsatzsteuer" not in source



def test_gbrief2_template_compiles(render_context):
    """User-contributed g-brief2 template (customized class with letterhead
    columns), really compiled per language and draft mode. Skipped without
    a LaTeX toolchain."""
    from ims.plugins import PluginError

    render_context["invoice"]["tax_ids"] = [
        {"kind": "vat_id", "label": "USt-IdNr.", "value": "DE123456789"}
    ]
    render_context["invoice"]["user"]["iban"] = "DE89370400440532013000"
    render_context["invoice"]["user"]["bank_name"] = "Musterbank"
    render_context["invoice"]["user"]["email"] = "max@example.org"
    render_context["invoice"]["user"]["www"] = "example.org"
    render_context["invoice"]["user"]["phone"] = "+49 30 1234"
    render_context["invoice"]["user"]["mobile"] = "+49 170 5678"
    for locale in ("de_DE", "en_GB"):
        for draft in (True, False):
            render_context["invoice"]["user"]["locale_invoices"] = locale
            render_context["invoice"]["draft"] = draft
            try:
                source, pdf = INVOICE_TEMPLATES["gbrief2"].render(render_context)
            except PluginError as exc:
                if "LaTeX" in str(exc) and "compilation" not in str(exc):
                    pytest.skip("no LaTeX toolchain")
                raise
            assert pdf.startswith(b"%PDF"), (locale, draft)
            assert "DE89370400440532013000" in source
            assert "max@example.org" in source and "example.org" in source
            assert "+49 30 1234" in source and "+49 170 5678" in source
            assert "provide=*" not in source  # class handles babel itself


def test_gbrief2_compiles_reverse_charge_with_items(render_context):
    """The user-reported case: reverse charge + items + the customer's
    VAT id in the address block, REALLY compiled. A bare
    \\VAR{invoice.customer_tax_id} once rendered the structured dict
    (braces, underscores) into the address and broke pdflatex - the
    monkeypatched compile tests never saw it."""
    from ims.plugins import PluginError

    inv = render_context["invoice"]
    inv["vat_treatment"] = "reverse_charge"
    inv["vat_perc"] = None
    inv["vat_abs"] = None
    inv["no_vat"] = True
    inv["vat_notice"] = "Steuerschuldnerschaft des Leistungsempfängers"
    # reverse charge lawfully requires the issuer's VAT id (the fixture
    # user only has a Steuernummer, whose label has no long form)
    inv["issuer_tax_id"] = {"kind": "vat_id", "value": "DE123456789"}
    inv["customer_tax_id"] = {
        "kind": "customer_vat_id",
        "label": "USt-IdNr. des Leistungsempfängers",
        "value": "FR40303265045",
    }
    inv["line_items"] = [
        {"pos": 1, "desc": "Beratung", "amount": Decimal("100.00"),
         "quantity": None, "vat_perc": None, "vat_abs": None,
         "amount_gross": Decimal("100.00")},
    ]
    try:
        source, pdf = INVOICE_TEMPLATES["gbrief2"].render(render_context)
    except PluginError as exc:
        if "LaTeX" in str(exc) and "compilation" not in str(exc):
            pytest.skip("no LaTeX toolchain")
        raise
    assert pdf.startswith(b"%PDF")
    assert "FR40303265045" in source
    assert "'kind'" not in source  # never the raw dict


def test_gbrief2_letterhead_stable_under_reverse_charge(monkeypatch):
    """The letterhead always shows the issuer's own identifier; the
    reverse-charge pair (§ 14a: both parties' USt-IdNr) is printed in the
    body instead of reshaping the letterhead."""
    import ims.plugins.invoice_templates.latex_gbrief2 as gbrief2

    load_builtin_plugins()
    monkeypatch.setattr(gbrief2, "latex_to_pdf", lambda source, resource_dir=None: b"")
    user = User(
        username="a", password_hash="x", name="Max", entity=0,
        street="Weg", house_nr="1", zip_code="1", city="B", country_id="DE",
        currency="EUR", locale_invoices="de_DE",
        tax_number="12/345/67890", vat_id="DE123456789",
    )
    client = Client(
        name="ACME SARL", entity=0, street="Rue", house_nr="2", zip_code="2",
        city="Paris", country_id="FR", vat_id="FR40303265045",
    )
    invoice = Invoice(
        template_id="gbrief2", vat_treatment="reverse_charge", number="26-00001",
        amount=Decimal("100.00"), vat_perc=None,
        salutation="s", body="b", footer="f", valediction="v", signature="sig",
        date_issued=datetime(2026, 7, 5), date_service_start=date(2026, 6, 1),
        date_service_end=date(2026, 6, 30), draft=False,
    )
    ctx = build_render_context(
        user, client, invoice, date(2026, 1, 1),
        resolve_tax_ids(user, client, invoice),
    )
    source, _ = INVOICE_TEMPLATES["gbrief2"].render(ctx)
    # letterhead: the issuer's own identifier, without the pair labels
    assert r"\NameZeileE{\ZeilenLabel{\textbf{USt-IdNr.}} DE123456789}" in source
    assert "NameZeileF" not in source  # the letterhead never grows a 2nd line
    # the InfoBlock (right of the address window) is the ONE place
    # carrying the § 14a pair, with the LONG party-disambiguated labels
    # (label and value on separate lines - layout is the template's
    # business, presence is the contract). Labels come from the catalog -
    # assert against it, not literals
    from ims.l10n import document_string
    for label, value in (
        (document_string("tax_id_label.issuer_vat_id", "de"), "DE123456789"),
        (document_string("tax_id_label.customer_vat_id", "de"), "FR40303265045"),
    ):
        assert label in source and value in source

def test_scrlttr2_template_compiles(render_context):
    """The scrlttr2 plugin configures the maintained KOMA class instead of
    forking it; really compiled per language and draft mode (babel
    provide=* avoids the legacy .ldf dependency). Skipped without a LaTeX
    toolchain."""
    from ims.plugins import PluginError

    # markers come from issuer_tax_id in the first-page footer (the
    # fixture user has only a Steuernummer configured)
    markers = {
        "de_DE": document_string("tax_id_label.tax_number", "de"),
        "en_GB": document_string("tax_id_label.tax_number", "en"),
    }
    for locale, marker in markers.items():
        for draft in (True, False):
            render_context["invoice"]["user"]["locale_invoices"] = locale
            render_context["invoice"]["draft"] = draft
            try:
                source, pdf = INVOICE_TEMPLATES["scrlttr2"].render(render_context)
            except PluginError as exc:
                if "LaTeX" in str(exc) and "compilation" not in str(exc):
                    pytest.skip("no LaTeX toolchain")
                raise
            assert pdf.startswith(b"%PDF"), (locale, draft)
            assert "scrlttr2" in source and "provide=*" in source
            assert marker in source


def test_gbrief2_reminder_letter_compiles(render_context):
    """The payment-reminder letter (reminder.tex), really compiled: user
    prose is escaped, the subject carries the escalation name and the
    reference to the chased invoice."""
    from ims.plugins import PluginError
    from ims.services.reminders import build_notice_context

    user = User(
        username="a", password_hash="x", name="Mustermann & Söhne", entity=0,
        street="Weg", house_nr="1", zip_code="1", city="B", country_id="DE",
        currency="EUR", locale_invoices="de_DE", tax_number="12/345/67890",
    )
    client = Client(
        name="100% Fancy GmbH", entity=0, street="S", house_nr="2",
        zip_code="2", city="H", country_id="DE",
    )
    invoice = Invoice(
        template_id="gbrief2", vat_treatment="standard", number="26-00042",
        amount=Decimal("100.00"), vat_perc=Decimal("19.00"),
        date_issued=datetime(2026, 7, 1),
    )
    ctx = build_notice_context(
        user, client, invoice,
        name="1. Mahnung",
        prose={"body": "50% *offen* für ::invoice_number:: & Co."},
    )
    load_builtin_plugins()
    try:
        source, pdf = INVOICE_TEMPLATES["gbrief2"].render_reminder(ctx)
    except PluginError as exc:
        if "LaTeX" in str(exc) and "compilation" not in str(exc):
            pytest.skip("no LaTeX toolchain")
        raise
    assert pdf.startswith(b"%PDF")
    assert r"1. Mahnung" in source
    assert "26-00042" in source
    assert r"50\% offen" in source.replace("\\%", "\\%") or r"50\%" in source
    assert r"\%" in source  # user prose escaped
    assert r"\emph{offen}" in source  # inline formatting, reminders too


def test_compiler_output_with_non_utf8_bytes(monkeypatch, tmp_path):
    """TeX logs are not guaranteed UTF-8 (T1 "Missing character"
    warnings write 8-bit bytes, latexmk chatter is locale-dependent).
    text=True once decoded the log strictly BEFORE the returncode
    check, so a stray 0xfc turned even a SUCCESSFUL compile into a
    UnicodeDecodeError 500 (hit in production by a payment-notice
    render). Bytes mode: success never decodes the log, failure decodes
    tolerantly into the PluginError markers."""
    from pathlib import Path
    from subprocess import CompletedProcess

    from ims.plugins import PluginError, renderers

    monkeypatch.setattr(
        renderers.shutil, "which",
        lambda name: "/usr/bin/latexmk" if name == "latexmk" else None,
    )

    # success with a dirty log: the log is never decoded at all
    def run_ok(cmd, cwd, **kwargs):
        Path(cwd, "invoice.pdf").write_bytes(b"%PDF-fake")
        return CompletedProcess(cmd, 0, stdout=b"Missing character: \xfc\n", stderr=b"")

    monkeypatch.setattr(renderers.subprocess, "run", run_ok)
    assert renderers.latex_to_pdf("\\documentclass{article}") == b"%PDF-fake"

    # failure with dirty bytes: PluginError with the marker line, the
    # odd byte surfaced as an escape - never a UnicodeDecodeError
    def run_fail(cmd, cwd, **kwargs):
        return CompletedProcess(
            cmd, 1,
            stdout=b"! Undefined control sequence near \xfc.\n",
            stderr=b"\xfc chatter",
        )

    monkeypatch.setattr(renderers.subprocess, "run", run_fail)
    with pytest.raises(PluginError) as err:
        renderers.latex_to_pdf("\\documentclass{article}")
    assert "Undefined control sequence" in str(err.value)
    assert "\\xfc" in str(err.value)


LAYOUT_PROSE = {
    # salutation, valediction and signature reach g-brief2's \Anrede,
    # \Gruss and \Unterschrift, whose arguments are not \long: a \par
    # token in the centering markup would abort the compile there
    "salutation": "->[Sehr geehrte Damen und Herren,]{.large}<-",
    "body": ("Davor.\n->**Mitte**<-\n[groß]{.large} und [klein]{.small}.\n"
             "->Eine lange zentrierte Zeile, die über die verfügbare Breite "
             "des Briefkörpers hinaus umbrechen muss & dabei zentriert bleibt<-\n"
             "Danach."),
    "payment_terms": "->[Zahlbar sofort]{.large}<-\nohne Abzug",
    "footer": "[Kleingedrucktes]{.small}\n->Zentrierter Fuß<-",
    "valediction": "->Mit freundlichen Grüßen<-",
    "signature": "->[Mustermann & Söhne]{.small}<-",
}


@pytest.mark.parametrize("template_id", ["gbrief2", "scrlttr2"])
def test_layout_markup_compiles_in_every_prose_field(render_context, template_id):
    """Sizes and centered lines in every prose field, REALLY compiled -
    centering must work inside the letter classes' macro arguments and
    as the first, a middle and the last line of a field."""
    from ims.plugins import PluginError

    render_context["invoice"].update(LAYOUT_PROSE)
    try:
        source, pdf = INVOICE_TEMPLATES[template_id].render(render_context)
    except PluginError as exc:
        if "LaTeX" in str(exc) and "compilation" not in str(exc):
            pytest.skip("no LaTeX toolchain")
        raise
    assert pdf.startswith(b"%PDF")
    assert "{\\centering \\textbf{Mitte}}" in source
    assert "{\\large groß}" in source and "{\\small klein}" in source


def test_layout_markup_compiles_in_gbrief2_reminder():
    from ims.plugins import PluginError
    from ims.services.reminders import build_notice_context

    user = User(
        username="a", password_hash="x", name="Max", entity=0,
        street="Weg", house_nr="1", zip_code="1", city="B", country_id="DE",
        currency="EUR", locale_invoices="de_DE", tax_number="12/345/67890",
    )
    client = Client(name="ACME", entity=0, street="S", house_nr="2",
                    zip_code="2", city="H", country_id="DE")
    invoice = Invoice(
        template_id="gbrief2", vat_treatment="standard", number="26-00042",
        amount=Decimal("100.00"), vat_perc=Decimal("19.00"),
        date_issued=datetime(2026, 7, 1),
    )
    ctx = build_notice_context(
        user, client, invoice, name="1. Mahnung",
        prose={key: LAYOUT_PROSE[key]
               for key in ("salutation", "body", "valediction", "signature")},
    )
    load_builtin_plugins()
    try:
        source, pdf = INVOICE_TEMPLATES["gbrief2"].render_reminder(ctx)
    except PluginError as exc:
        if "LaTeX" in str(exc) and "compilation" not in str(exc):
            pytest.skip("no LaTeX toolchain")
        raise
    assert pdf.startswith(b"%PDF")
    assert "\\Anrede{\\noindent\\parbox" in source
