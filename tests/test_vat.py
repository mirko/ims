"""VAT treatments: issuer/recipient consistency, mandatory notices and
tax-ID lines, and template capability enforcement (an invoice a template
cannot render correctly is rejected, never rendered incompletely)."""

from base64 import b64decode

import pytest

from ims.l10n import document_string
from ims.plugins import INVOICE_TEMPLATES, load_builtin_plugins
from ims.plugins.invoice_templates.simple_text import SimpleText

from .conftest import api_headers, invoice_payload, login
from .test_settings import _current_settings


class _LimitedTemplate(SimpleText):
    """Supports standard treatment with items, but no multi-rate breakdown
    and no non-standard treatments."""

    id = "t-limitd1"
    name = "Limited template"
    features = dict(
        SimpleText.features,
        vat_treatments=["standard"],
        vat_breakdown_multi_rate=False,
    )


@pytest.fixture
def limited_template():
    load_builtin_plugins()
    plugin = _LimitedTemplate()
    INVOICE_TEMPLATES[plugin.id] = plugin
    yield
    del INVOICE_TEMPLATES[plugin.id]


def _create_client(testapp, token, payload, **overrides):
    return testapp.post_json(
        "/api/clients", dict(payload, **overrides), headers=api_headers(token), status=201
    ).json


def _make_small_business(testapp, token):
    body = _current_settings(testapp)
    body["vats_id"] = None
    testapp.put_json("/api/user", body, headers=api_headers(token), status=200)


def _final_text(created) -> str:
    return b64decode(created["final"]).decode()


def test_small_business_invoice_carries_the_19_ustg_notice(testapp, client_payload):
    token = login(testapp)
    _make_small_business(testapp, token)
    client = _create_client(testapp, token, client_payload)

    created = testapp.post_json(
        "/api/invoices",
        invoice_payload(client["id"], vat_treatment="small_business", vat_perc=None),
        headers=api_headers(token),
        status=201,
    ).json
    assert created["vat_treatment"] == "small_business"
    assert created["amount_gross"] == created["amount"]  # never any VAT
    text = _final_text(created)
    # mandatory § 19 notice, localized (alice invoices in de_DE)
    # the WORDING is free; the catalog value must appear in the document
    # and must satisfy the legal content (a hint to § 19)
    notice = document_string("vat_notice.small_business", "de")
    assert notice in text
    assert "§ 19" in notice
    # issuer tax identifier still present (§ 14 Abs. 4 Nr. 2)
    assert f"{document_string('tax_id_label.vat_id', 'de')}: DE123456789" in text


def test_treatment_must_match_issuer(testapp, client_payload):
    token = login(testapp)
    client = _create_client(testapp, token, client_payload)

    # regular issuer must not use the small business treatment
    res = testapp.post_json(
        "/api/invoices",
        invoice_payload(client["id"], vat_treatment="small_business", vat_perc=None),
        headers=api_headers(token),
        status=422,
    ).json
    assert "vat_treatment" in res["errors"]

    # and a small business issuer must not use standard
    _make_small_business(testapp, token)
    res = testapp.post_json(
        "/api/invoices",
        invoice_payload(client["id"]),  # standard, 19%
        headers=api_headers(token),
        status=422,
    ).json
    assert "vat_treatment" in res["errors"]


def test_rates_must_match_treatment(testapp, client_payload):
    token = login(testapp)
    client = _create_client(testapp, token, client_payload)

    # no-VAT treatment with a rate set
    res = testapp.post_json(
        "/api/invoices",
        invoice_payload(client["id"], vat_treatment="exempt", vat_perc="19.00"),
        headers=api_headers(token),
        status=422,
    ).json
    assert "vat_perc" in res["errors"]

    # standard without any rate
    res = testapp.post_json(
        "/api/invoices",
        invoice_payload(client["id"], vat_perc=None),
        headers=api_headers(token),
        status=422,
    ).json
    assert "vat_perc" in res["errors"]

    # standard with a rate-less item (mixed treatment is not supported)
    res = testapp.post_json(
        "/api/invoices",
        invoice_payload(
            client["id"],
            vat_perc=None,
            items=[
                {"desc": "A", "amount": "10.00", "vat_perc": "19.00"},
                {"desc": "B", "amount": "10.00", "vat_perc": None},
            ],
        ),
        headers=api_headers(token),
        status=422,
    ).json
    assert "items" in res["errors"]


def test_exempt_invoice_carries_a_notice(testapp, client_payload):
    token = login(testapp)
    client = _create_client(testapp, token, client_payload)
    created = testapp.post_json(
        "/api/invoices",
        invoice_payload(client["id"], vat_treatment="exempt", vat_perc=None),
        headers=api_headers(token),
        status=201,
    ).json
    assert "umsatzsteuerfrei" in _final_text(created)


def test_reverse_charge_requires_both_vat_ids(testapp, client_payload):
    token = login(testapp)

    # client without VAT ID: issuing must fail
    plain_client = _create_client(testapp, token, client_payload)
    res = testapp.post_json(
        "/api/invoices",
        invoice_payload(plain_client["id"], vat_treatment="reverse_charge", vat_perc=None),
        headers=api_headers(token),
        status=422,
    ).json
    assert "client" in res["errors"]["vat_treatment"][0]

    # client with VAT ID: succeeds, and the invoice names both IDs plus
    # the mandatory reverse-charge statement
    eu_client = _create_client(
        testapp, token, client_payload, name="ACME France", vat_id="FR40303265045"
    )
    created = testapp.post_json(
        "/api/invoices",
        invoice_payload(eu_client["id"], vat_treatment="reverse_charge", vat_perc=None),
        headers=api_headers(token),
        status=201,
    ).json
    text = _final_text(created)
    # PRESCRIBED wording (§ 14a Abs. 5 UStG) - this literal must never
    # be weakened to a catalog lookup; the catalog has to contain it
    assert "Steuerschuldnerschaft des Leistungsempfängers" in text
    # labels are free wording - assert values with their catalog labels
    from ims.l10n import document_string
    assert f"{document_string('tax_id_label.supplier_vat_id', 'de')}: DE123456789" in text
    assert f"{document_string('tax_id_label.customer_vat_id', 'de')}: FR40303265045" in text

    # issuer without own VAT ID (tax number alone is not enough here)
    body = _current_settings(testapp)
    body["vat_id"] = None
    testapp.put_json("/api/user", body, headers=api_headers(token), status=200)
    res = testapp.post_json(
        "/api/invoices",
        invoice_payload(eu_client["id"], vat_treatment="reverse_charge", vat_perc=None),
        headers=api_headers(token),
        status=422,
    ).json
    assert "Your own VAT ID" in res["errors"]["vat_treatment"][0]


def test_template_capabilities_are_enforced(testapp, client_payload, limited_template):
    token = login(testapp)
    client = _create_client(testapp, token, client_payload)

    # unsupported treatment
    res = testapp.post_json(
        "/api/invoices",
        invoice_payload(
            client["id"], template_id="t-limitd1", vat_treatment="exempt", vat_perc=None
        ),
        headers=api_headers(token),
        status=422,
    ).json
    assert "does not support" in res["errors"]["template_id"][0]

    # multiple VAT rates without breakdown support
    res = testapp.post_json(
        "/api/invoices",
        invoice_payload(
            client["id"],
            template_id="t-limitd1",
            vat_perc=None,
            items=[
                {"desc": "A", "amount": "10.00", "vat_perc": "19.00"},
                {"desc": "B", "amount": "10.00", "vat_perc": "7.00"},
            ],
        ),
        headers=api_headers(token),
        status=422,
    ).json
    assert "breakdown" in res["errors"]["template_id"][0]

    # within its capabilities the template works
    testapp.post_json(
        "/api/invoices",
        invoice_payload(client["id"], template_id="t-limitd1"),
        headers=api_headers(token),
        status=201,
    )


def test_tax_id_resolution_priority(testapp, client_payload):
    """Exactly one issuer identifier per invoice: vat_id, then ku_id
    (small-business invoices only), then tax_number."""
    token = login(testapp)
    _make_small_business(testapp, token)
    client = _create_client(testapp, token, client_payload)

    # alice holds vat_id AND tax_number: the VAT ID wins
    created = testapp.post_json(
        "/api/invoices",
        invoice_payload(client["id"], vat_treatment="small_business", vat_perc=None),
        headers=api_headers(token),
        status=201,
    ).json
    text = _final_text(created)
    assert f"{document_string('tax_id_label.vat_id', 'de')}: DE123456789" in text
    assert "Steuernummer:" not in text  # one identifier, not two

    # without a VAT ID, the KU-IdNr serves on small-business invoices
    body = _current_settings(testapp)
    body["vat_id"] = None
    body["ku_id"] = "DE123456789-KU"
    testapp.put_json("/api/user", body, headers=api_headers(token), status=200)
    created = testapp.post_json(
        "/api/invoices",
        invoice_payload(client["id"], vat_treatment="small_business", vat_perc=None),
        headers=api_headers(token),
        status=201,
    ).json
    assert "Kleinunternehmer-IdNr.: DE123456789-KU" in _final_text(created)


def test_ku_id_requires_small_business_profile(testapp, client_payload):
    """A KU-IdNr presupposes the EU small business scheme; a regular
    profile cannot store one, and vat_id/ku_id are mutually exclusive."""
    token = login(testapp)

    # regular profile (vats_id set) with a KU-IdNr: rejected
    body = _current_settings(testapp)
    body["vat_id"] = None
    body["ku_id"] = "DE123456789-KU"
    res = testapp.put_json("/api/user", body, headers=api_headers(token), status=422).json
    assert "ku_id" in res["errors"]

    # both EU identifiers at once: rejected
    _make_small_business(testapp, token)
    body = _current_settings(testapp)
    body["ku_id"] = "DE123456789-KU"  # vat_id still set from the fixture
    res = testapp.put_json("/api/user", body, headers=api_headers(token), status=422).json
    assert "ku_id" in res["errors"]


def test_ku_only_resolution_guard_stays_defensive():
    """The schema makes tax_number mandatory, so a KU-only profile cannot
    arise through the API - but the pipeline guard must survive direct
    database states all the same."""
    import pytest as _pytest

    from ims.models import Client, Invoice, User
    from ims.services.issuing import InvoiceValidationError, resolve_issuer_tax_ids

    user = User(username="x", password_hash="x", ku_id="DE123456789-KU")
    invoice = Invoice(vat_treatment="standard")
    with _pytest.raises(InvoiceValidationError):
        resolve_issuer_tax_ids(user, Client(name="c"), invoice)


def test_tax_number_is_mandatory(testapp):
    """Every German business has a Finanzamt-issued Steuernummer, so the
    profile requires it - with it present, the identifier resolution
    always has a lawful fallback (§ 14 Abs. 4 Nr. 2)."""
    token = login(testapp)
    body = _current_settings(testapp)
    body["tax_number"] = None
    res = testapp.put_json("/api/user", body, headers=api_headers(token), status=422).json
    assert "tax_number" in res["errors"]


def test_missing_identifier_fails_at_issue(testapp, db, client_payload):
    """Directly manipulated database state without any identifier still
    fails cleanly at issue time (set_up check -> 412), never rendering an
    invoice that lacks the mandatory identifier."""
    from sqlalchemy import update

    from ims.models import User

    token = login(testapp)
    client = _create_client(testapp, token, client_payload)
    db(lambda dbsession: dbsession.execute(
        update(User).where(User.username == "alice").values(tax_number=None, vat_id=None)
    ))
    res = testapp.post_json(
        "/api/invoices",
        invoice_payload(client["id"]),
        headers=api_headers(token),
        status=412,
    ).json
    assert "not fully configured" in res["exception"]


def test_client_vat_id_roundtrip(testapp, client_payload):
    token = login(testapp)
    created = _create_client(
        testapp, token, client_payload, vat_id="ATU99999999"
    )
    assert created["vat_id"] == "ATU99999999"
    fetched = testapp.get(f"/api/clients/{created['id']}", status=200).json
    assert fetched["vat_id"] == "ATU99999999"

def test_gross_equals_net_plus_vat_structurally():
    """The printed invoice states net, VAT and gross; the three MUST sum
    exactly. Gross is therefore derived additively from the quantized VAT,
    never as an independent net*(1+rate) rounding - and the awkward-rate
    cases below would expose any regression. Also guards the direction:
    the backend only ever adds VAT to net; it never derives net from
    gross."""
    from decimal import Decimal

    from ims.models import Invoice, InvoiceItem

    rates = [Decimal("19.00"), Decimal("7.00"), Decimal("8.25"), Decimal("16.00")]
    amounts = [Decimal(x) for x in ("0.01", "0.05", "0.50", "1.50", "33.33", "99.99", "-0.05", "-1.50")]

    for rate in rates:
        for amount in amounts:
            inv = Invoice(amount=amount, vat_perc=rate, draft=False)
            assert inv.amount_gross == amount + inv.vat_abs, (amount, rate)

    # with items: total gross == total net + the sum of the per-rate
    # VAT breakdown shown on the document
    items = [
        InvoiceItem(pos=1, desc="a", amount=Decimal("0.05"), vat_perc=Decimal("19.00")),
        InvoiceItem(pos=2, desc="b", amount=Decimal("1.50"), vat_perc=Decimal("19.00")),
        InvoiceItem(pos=3, desc="c", amount=Decimal("33.33"), vat_perc=Decimal("7.00")),
        InvoiceItem(pos=4, desc="d", amount=Decimal("2.22"), vat_perc=Decimal("0.00")),
    ]
    inv = Invoice(amount=sum(i.amount for i in items), draft=False, items=items)
    assert inv.amount_gross == inv.amount + sum(inv.vat_abs.values())
    # every item's own triple sums as well
    for item in items:
        expected = item.amount + (item.vat_abs or Decimal("0"))
        assert item.amount_gross == expected


def test_template_language_capability(testapp, client_payload):
    """Templates with fixed wording declare their document languages; the
    pipeline refuses other invoice locales (a German g-brief rendering an
    English invoice would produce a mixed-language document). The
    language-neutral text template serves any locale via catalog labels."""
    token = login(testapp)
    client = _create_client(testapp, token, client_payload)

    # alice invoices in de_DE: the neutral template renders German labels
    created = testapp.post_json(
        "/api/invoices", invoice_payload(client["id"]),
        headers=api_headers(token), status=201,
    ).json
    text = _final_text(created)
    assert "Rechnung " in text and "GESAMTBETRAG" in text

    # switch the invoice locale to English (not business-year-frozen)
    body = _current_settings(testapp)
    body["locale_invoices"] = "en_GB"
    testapp.put_json("/api/user", body, headers=api_headers(token), status=200)

    # the g-brief passes the language capability for English: with a
    # LaTeX toolchain installed this yields a real PDF; without one it
    # fails AFTER the capability check (412 naming LaTeX)
    res = testapp.post_json(
        "/api/invoices",
        invoice_payload(client["id"], template_id="bc70dee1"),
        headers=api_headers(token), status="*",
    )
    if res.status_int == 201:
        assert res.json["final"].startswith("JVBERi")  # base64 "%PDF"
    else:
        assert res.status_int == 412 and "LaTeX" in res.json["exception"]

    # but a language outside its class-bounded set is refused up front
    body = _current_settings(testapp)
    body["locale_invoices"] = "fr_FR"
    testapp.put_json("/api/user", body, headers=api_headers(token), status=200)
    res = testapp.post_json(
        "/api/invoices",
        invoice_payload(client["id"], template_id="bc70dee1"),
        headers=api_headers(token), status=422,
    ).json
    assert "only renders documents in" in res["errors"]["template_id"][0]

    # restore English for the closing assertions
    body["locale_invoices"] = "en_GB"
    testapp.put_json("/api/user", body, headers=api_headers(token), status=200)

    # the neutral template now renders English labels
    created = testapp.post_json(
        "/api/invoices", invoice_payload(client["id"]),
        headers=api_headers(token), status=201,
    ).json
    text = _final_text(created)
    assert "Invoice " in text and "TOTAL" in text


def test_non_taxable_abroad_treatment(testapp, client_payload):
    """Place of supply abroad (§ 3a UStG): no VAT, the nicht-steuerbar
    notice (NOT the § 4 exempt wording), the issuer's own identifier -
    no counterparty requirements (B2C third country is legal)."""
    token = login(testapp)
    client_id = testapp.post_json(
        "/api/clients", dict(client_payload, country_id="US"),
        headers=api_headers(token), status=201,
    ).json["id"]

    # VAT rates are rejected under this treatment
    bad = invoice_payload(client_id, vat_treatment="non_taxable_abroad")
    res = testapp.post_json("/api/invoices", bad, headers=api_headers(token), status=422).json
    assert "vat_perc" in res["errors"]

    payload = invoice_payload(client_id, vat_treatment="non_taxable_abroad", vat_perc=None)
    created = testapp.post_json(
        "/api/invoices", payload, headers=api_headers(token), status=201
    ).json
    assert created["amount_gross"] == created["amount"]
    text = b64decode(created["final"]).decode()
    notice = document_string("vat_notice.non_taxable_abroad", "de")
    assert notice in text
    # the § 4 exempt notice must not leak into this treatment
    assert document_string("vat_notice.exempt", "de") not in text
    assert f"{document_string('tax_id_label.vat_id', 'de')}: DE123456789" in text


def test_non_taxable_abroad_for_small_business_issuer(testapp, client_payload):
    """issuer "any": Kleinunternehmer invoice a US client without the
    (inapposite) § 19 notice."""
    token = login(testapp)
    body = _current_settings(testapp)
    body["vats_id"] = None
    body["vat_id"] = None
    testapp.put_json("/api/user", body, headers=api_headers(token), status=200)

    client_id = testapp.post_json(
        "/api/clients", dict(client_payload, country_id="US"),
        headers=api_headers(token), status=201,
    ).json["id"]
    created = testapp.post_json(
        "/api/invoices",
        invoice_payload(client_id, vat_treatment="non_taxable_abroad", vat_perc=None),
        headers=api_headers(token), status=201,
    ).json
    text = b64decode(created["final"]).decode()
    assert document_string("vat_notice.non_taxable_abroad", "de") in text
    assert document_string("vat_notice.small_business", "de") not in text
    assert f"{document_string('tax_id_label.tax_number', 'de')}: 12/345/67890" in text


def test_cancellation_references_original_and_drops_prose(testapp, client_payload):
    """The rendered cancellation carries the reference to the original
    invoice (number + its date; § 31 Abs. 5 UStDV lets that reference
    import the original's supply description) and does NOT copy body or
    footer - a cancellation requests no payment and describes nothing
    beyond what the reference imports."""
    from babel.dates import format_date
    from datetime import datetime

    token = login(testapp)
    client_id = testapp.post_json(
        "/api/clients", client_payload, headers=api_headers(token), status=201
    ).json["id"]
    created = testapp.post_json(
        "/api/invoices",
        invoice_payload(client_id, body="Tätigkeit: Beratung im Juni.",
                        footer="Bitte überweisen Sie den Gesamtbetrag."),
        headers=api_headers(token), status=201,
    ).json
    cancellation = testapp.post(
        f"/api/invoices/{created['id']}/cancel", headers=api_headers(token), status=200
    ).json
    assert cancellation["body"] is None
    assert cancellation["footer"] is None
    assert cancellation["salutation"] is None
    assert cancellation["valediction"] is None

    text = b64decode(
        testapp.get(f"/api/invoices/{cancellation['id']}", status=200).json["final"]
    ).decode()
    expected = document_string("doc_label.cancellation", "de").format(
        number=created["number"],
        date=format_date(
            datetime.fromisoformat(created["date_issued"]), format="medium", locale="de_DE"
        ),
    )
    assert expected in text
    assert "Tätigkeit: Beratung im Juni." not in text
    assert "Bitte überweisen Sie den Gesamtbetrag." not in text


def test_cancellation_accepts_prose_overrides(testapp, client_payload):
    """The cancellation form submits optional prose; everything else is
    derived from the original by construction. Unset fields stay None."""
    token = login(testapp)
    client_id = testapp.post_json(
        "/api/clients", client_payload, headers=api_headers(token), status=201
    ).json["id"]
    created = testapp.post_json(
        "/api/invoices", invoice_payload(client_id), headers=api_headers(token), status=201
    ).json
    # non-prose fields in the payload are REJECTED, not silently ignored
    res = testapp.post_json(
        f"/api/invoices/{created['id']}/cancel",
        {"salutation": "x", "amount": "999.99"},
        headers=api_headers(token), status=422,
    ).json
    assert "amount" in res["errors"]

    cancellation = testapp.post_json(
        f"/api/invoices/{created['id']}/cancel",
        {"salutation": "Sehr geehrte Damen und Herren,", "body": None,
         "footer": "STORNO-FUSS"},
        headers=api_headers(token), status=200,
    ).json
    assert cancellation["salutation"] == "Sehr geehrte Damen und Herren,"
    assert cancellation["footer"] == "STORNO-FUSS"
    assert cancellation["body"] is None
    assert cancellation["valediction"] is None
    # amounts always derive from the original, negated
    assert cancellation["amount"] == "-" + created["amount"]
    text = b64decode(
        testapp.get(f"/api/invoices/{cancellation['id']}", status=200).json["final"]
    ).decode()
    assert "STORNO-FUSS" in text
