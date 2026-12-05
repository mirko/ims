"""E-invoices: ZUGFeRD 2.3 XRECHNUNG profile - PDF/A-3 hybrid with an
XRechnung-conformant CII XML embedded. Off by default (byte-for-byte
today's behavior); when on, the XRechnung CIUS's extra requiredness is
enforced BEFORE the number claim. Full conformance (KoSIT validator,
veraPDF) is a manual acceptance step - these tests pin structure,
mapping and the hybrid markers."""

import time
from base64 import b64decode
from xml.etree import ElementTree

import pytest

from ims.services.einvoice import GUIDELINE_URN

from .conftest import api_headers, invoice_payload, login
from .test_settings import _current_settings

NS = {
    "rsm": "urn:un:unece:uncefact:data:standard:CrossIndustryInvoice:100",
    "ram": "urn:un:unece:uncefact:data:standard:ReusableAggregateBusinessInformationEntity:100",
    "udt": "urn:un:unece:uncefact:data:standard:UnqualifiedDataType:100",
}


def enable_einvoice(testapp, token):
    body = _current_settings(testapp)
    body.update(einvoice=True, phone="+49 30 123456", iban="DE02120300000000202051")
    testapp.put_json("/api/user", body, headers=api_headers(token), status=200)


def einvoice_client(testapp, token, payload, **extra):
    body = dict(payload, buyer_reference="04011000-1234512345-06", **extra)
    return testapp.post_json(
        "/api/clients", body, headers=api_headers(token), status=201
    ).json


def gbrief_payload(client_id, **overrides):
    payload = invoice_payload(client_id, template_id="gbrief2")
    payload.update(overrides)
    return payload


def xml_of(testapp, invoice_id):
    res = testapp.get(f"/api/invoices/{invoice_id}/einvoice", status=200)
    assert res.content_type == "application/xml"
    return ElementTree.fromstring(res.body)


def test_off_by_default_nothing_changes(testapp, client_payload):
    token = login(testapp)
    client_id = testapp.post_json(
        "/api/clients", client_payload, headers=api_headers(token), status=201
    ).json["id"]
    created = testapp.post_json(
        "/api/invoices", invoice_payload(client_id),
        headers=api_headers(token), status=201,
    ).json
    assert created["has_einvoice"] is False
    testapp.get(f"/api/invoices/{created['id']}/einvoice", status=404)


def test_off_means_no_pdfa_baggage(testapp, client_payload):
    """The pdfx machinery is gated on the render-context flag: plain
    users' LaTeX invoices compile WITHOUT the PDF/A block."""
    token = login(testapp)
    client_id = testapp.post_json(
        "/api/clients", client_payload, headers=api_headers(token), status=201
    ).json["id"]
    created = testapp.post_json(
        "/api/invoices", gbrief_payload(client_id),
        headers=api_headers(token), status=201,
    ).json
    assert "pdfx" not in created["number"]  # touch the payload once
    pdf = b64decode(created["final"])
    assert pdf.startswith(b"%PDF") and b"pdfaid" not in pdf


def test_hybrid_invoice_and_xml_content(testapp, client_payload):
    token = login(testapp)
    enable_einvoice(testapp, token)
    client = einvoice_client(testapp, token, client_payload)

    created = testapp.post_json(
        "/api/invoices",
        gbrief_payload(client["id"], amount="0", vat_perc=None,
                       items=[{"desc": "Beratung", "amount": "120.00",
                               "quantity": "8", "unit": "HUR",
                               "vat_perc": "19.00"}]),
        headers=api_headers(token), status=201,
    ).json
    assert created["has_einvoice"] is True

    # the hybrid: PDF/A-3 markers survive, the attachment is declared
    pdf = b64decode(created["final"])
    assert pdf.startswith(b"%PDF")
    assert b"xrechnung.xml" in pdf
    assert b"AFRelationship" in pdf and b"Alternative" in pdf
    assert b"ConformanceLevel" in pdf and b"XRECHNUNG" in pdf
    assert b"pdfaid" in pdf  # the pdfx-produced PDF/A identification survives

    # the XML mirrors the stored invoice
    root = xml_of(testapp, created["id"])
    assert root.findtext(".//ram:GuidelineSpecifiedDocumentContextParameter/ram:ID", namespaces=NS) == GUIDELINE_URN
    doc = root.find("rsm:ExchangedDocument", NS)
    assert doc.findtext("ram:ID", namespaces=NS) == created["number"]
    assert doc.findtext("ram:TypeCode", namespaces=NS) == "380"
    assert root.findtext(".//ram:BuyerReference", namespaces=NS) == "04011000-1234512345-06"
    assert root.findtext(".//ram:PayeePartyCreditorFinancialAccount/ram:IBANID", namespaces=NS) == "DE02120300000000202051"
    qty = root.find(".//ram:BilledQuantity", NS)
    assert qty.get("unitCode") == "HUR" and qty.text == "8.000"
    summation = root.find(".//ram:SpecifiedTradeSettlementHeaderMonetarySummation", NS)
    assert summation.findtext("ram:LineTotalAmount", namespaces=NS) == created["amount"]
    assert summation.findtext("ram:GrandTotalAmount", namespaces=NS) == created["amount_gross"]
    assert summation.findtext("ram:TaxTotalAmount", namespaces=NS) == created["vat_abs"]["19.00"]
    tax = root.find(".//ram:ApplicableHeaderTradeSettlement/ram:ApplicableTradeTax", NS)
    assert tax.findtext("ram:CategoryCode", namespaces=NS) == "S"
    assert tax.findtext("ram:RateApplicablePercent", namespaces=NS) == "19.00"


def test_cancellation_is_384_with_negatives_and_bg3(testapp, client_payload):
    token = login(testapp)
    enable_einvoice(testapp, token)
    client = einvoice_client(testapp, token, client_payload)
    created = testapp.post_json(
        "/api/invoices", gbrief_payload(client["id"], amount_desc="Beratung"),
        headers=api_headers(token), status=201,
    ).json
    cancellation = testapp.post(
        f"/api/invoices/{created['id']}/cancel",
        headers=api_headers(token), status=200,
    ).json
    assert cancellation["has_einvoice"] is True
    root = xml_of(testapp, cancellation["id"])
    doc = root.find("rsm:ExchangedDocument", NS)
    assert doc.findtext("ram:TypeCode", namespaces=NS) == "384"
    summation = root.find(".//ram:SpecifiedTradeSettlementHeaderMonetarySummation", NS)
    assert summation.findtext("ram:GrandTotalAmount", namespaces=NS).startswith("-")
    ref = root.find(".//ram:InvoiceReferencedDocument", NS)
    assert ref.findtext("ram:IssuerAssignedID", namespaces=NS) == created["number"]


def test_one_sum_invoice_uses_lump_sum_line(testapp, client_payload):
    token = login(testapp)
    enable_einvoice(testapp, token)
    client = einvoice_client(testapp, token, client_payload)
    created = testapp.post_json(
        "/api/invoices",
        gbrief_payload(client["id"], amount_desc="Beratungsleistungen Juni"),
        headers=api_headers(token), status=201,
    ).json
    root = xml_of(testapp, created["id"])
    line = root.find(".//ram:IncludedSupplyChainTradeLineItem", NS)
    assert line.findtext(".//ram:Name", namespaces=NS) == "Beratungsleistungen Juni"
    qty = line.find(".//ram:BilledQuantity", NS)
    assert qty.get("unitCode") == "LS" and qty.text == "1"


def test_one_sum_einvoice_missing_amount_desc_is_keyed_to_the_field(
    testapp, client_payload
):
    """A no-items e-invoice with an empty Positionsbezeichnung is refused,
    and the 422 is keyed to `amount_desc` - the contract the invoice form
    relies on to highlight that field (it previously had no inline error
    element, so the failure looked silent)."""
    token = login(testapp)
    enable_einvoice(testapp, token)
    client = einvoice_client(testapp, token, client_payload)
    res = testapp.post_json(
        "/api/invoices",
        gbrief_payload(client["id"], amount_desc=""),
        headers=api_headers(token), status=422,
    ).json
    assert "amount_desc" in res["errors"]
    assert res["errors"]["amount_desc"]  # carries a message to display


def test_requiredness_matrix(testapp, client_payload):
    token = login(testapp)
    enable_einvoice(testapp, token)
    complete = einvoice_client(testapp, token, client_payload)

    # template without PDF/A-3 output
    res = testapp.post_json(
        "/api/invoices", invoice_payload(complete["id"]),  # plain text
        headers=api_headers(token), status=422,
    ).json
    assert "template_id" in res["errors"]

    # one-sum without a line description
    res = testapp.post_json(
        "/api/invoices", gbrief_payload(complete["id"]),
        headers=api_headers(token), status=422,
    ).json
    assert "amount_desc" in res["errors"]

    # the client's e-mail gap surfaces on SAVE while the toggle is on;
    # its buyer reference is only a default (the invoice carries its own)
    res = testapp.post_json(
        "/api/clients", dict(client_payload, name="Unvollständig", email=None),
        headers=api_headers(token), status=422,
    ).json
    assert set(res["errors"]) == {"email"}
    no_default = testapp.post_json(
        "/api/clients", dict(client_payload, name="Ohne Vorgabe", email="x@example.org"),
        headers=api_headers(token), status=201,
    ).json
    # ...so the reference is required on the INVOICE: neither the invoice
    # nor the client has one -> refused, keyed to the invoice field
    res = testapp.post_json(
        "/api/invoices", gbrief_payload(no_default["id"], amount_desc="Leistung"),
        headers=api_headers(token), status=422,
    ).json
    assert "buyer_reference" in res["errors"]

    # ...and at issue for clients saved before the toggle: simulate by
    # disabling, saving, re-enabling
    body = _current_settings(testapp)
    body["einvoice"] = False
    testapp.put_json("/api/user", body, headers=api_headers(token), status=200)
    legacy = testapp.post_json(
        "/api/clients", dict(client_payload, name="Altkunde", email=None),
        headers=api_headers(token), status=201,
    ).json
    enable_einvoice(testapp, token)
    res = testapp.post_json(
        "/api/invoices",
        gbrief_payload(legacy["id"], amount_desc="Leistung"),
        headers=api_headers(token), status=422,
    ).json
    assert "client_id" in res["errors"]
    assert "e-mail address" in res["errors"]["client_id"][0]

    # missing seller data is refused at SAVE, not at issue: e-invoicing
    # cannot be kept on without an IBAN, so the issue path no longer
    # re-checks the seller (see test_einvoice_seller_requirements_on_save).
    body = _current_settings(testapp)
    body.update(einvoice=True, iban="", phone="+49 30 123456")
    res = testapp.put_json(
        "/api/user", body, headers=api_headers(token), status=422
    ).json
    assert "iban" in res["errors"]


def test_einvoice_seller_requirements_on_save(testapp):
    """Turning e-invoicing on requires the seller data it depends on
    (a phone or mobile number, and an IBAN) at SAVE time, so the invariant
    holds and the invoice issue path need not re-check the seller."""
    token = login(testapp)
    body = _current_settings(testapp)
    # on without any contact number and without an IBAN: both flagged at once
    body.update(einvoice=True, phone="", mobile="", iban="")
    res = testapp.put_json(
        "/api/user", body, headers=api_headers(token), status=422
    ).json
    assert set(res["errors"]) == {"phone", "iban"}

    # a mobile number satisfies the phone-or-mobile requirement
    body.update(mobile="+49 170 12345")
    res = testapp.put_json(
        "/api/user", body, headers=api_headers(token), status=422
    ).json
    assert set(res["errors"]) == {"iban"}

    # complete -> saves
    body.update(iban="DE02120300000000202051")
    testapp.put_json("/api/user", body, headers=api_headers(token), status=200)

    # and it stays enforced: cannot drop the IBAN while the toggle is on
    body.update(iban="")
    res = testapp.put_json(
        "/api/user", body, headers=api_headers(token), status=422
    ).json
    assert "iban" in res["errors"]


def test_reissue_follows_the_current_setting(testapp, client_payload):
    """Re-issuing the last invoice applies the CURRENT e-invoice setting
    both ways. Switched off, the re-issued invoice kept the previous XML:
    e-invoice badge, XML download and mail attachment for a document
    that no longer contained it."""
    token = login(testapp)
    client = einvoice_client(testapp, token, client_payload, email="a@example.org")
    payload = gbrief_payload(client["id"], amount_desc="Beratung")
    inv = testapp.post_json("/api/invoices", payload,
                            headers=api_headers(token), status=201).json
    assert inv["has_einvoice"] is False

    enable_einvoice(testapp, token)
    on = testapp.put_json(f"/api/invoices/{inv['id']}", payload,
                          headers=api_headers(token), status=200).json
    assert on["number"] == inv["number"] and on["has_einvoice"] is True
    xml_of(testapp, inv["id"])

    body = _current_settings(testapp)
    body["einvoice"] = False
    testapp.put_json("/api/user", body, headers=api_headers(token), status=200)
    off = testapp.put_json(f"/api/invoices/{inv['id']}", payload,
                           headers=api_headers(token), status=200).json
    assert off["number"] == inv["number"] and off["has_einvoice"] is False
    testapp.get(f"/api/invoices/{inv['id']}/einvoice", status=404)


def test_einvoice_references_per_invoice(testapp, client_payload):
    """The buyer reference (BT-10) is the client's DEFAULT; the invoice
    may override it and freezes what it was issued with - a later change
    of the client's default leaves issued invoices alone. The order
    number (BT-13) is per invoice only. Plain invoices store neither."""
    token = login(testapp)
    client = einvoice_client(testapp, token, client_payload, email="a@example.org")
    default = client["buyer_reference"]

    def ref_of(inv_id):
        root = xml_of(testapp, inv_id)
        find = lambda path: root.find(path, NS)
        order = find(".//ram:BuyerOrderReferencedDocument/ram:IssuerAssignedID")
        return (find(".//ram:BuyerReference").text,
                order.text if order is not None else None)

    # plain invoice (toggle off): nothing stored, even when sent
    plain = testapp.post_json(
        "/api/invoices", gbrief_payload(client["id"], amount_desc="A",
                                        buyer_reference="X", order_reference="PO-0"),
        headers=api_headers(token), status=201).json
    assert plain["buyer_reference"] is None and plain["order_reference"] is None

    enable_einvoice(testapp, token)
    inherited = testapp.post_json(
        "/api/invoices", gbrief_payload(client["id"], amount_desc="A"),
        headers=api_headers(token), status=201).json
    assert inherited["buyer_reference"] == default
    assert ref_of(inherited["id"]) == (default, None)

    override = testapp.post_json(
        "/api/invoices", gbrief_payload(client["id"], amount_desc="B",
                                        buyer_reference="991-12345-67",
                                        order_reference="PO-4711"),
        headers=api_headers(token), status=201).json
    assert (override["buyer_reference"], override["order_reference"]) == (
        "991-12345-67", "PO-4711")
    assert ref_of(override["id"]) == ("991-12345-67", "PO-4711")

    # a changed client default does not touch issued invoices
    testapp.put_json(f"/api/clients/{client['id']}",
                     dict(client_payload, email="a@example.org",
                          buyer_reference="NEU-1"),
                     headers=api_headers(token), status=200)
    assert testapp.get(f"/api/invoices/{inherited['id']}").json["buyer_reference"] == default

    # cancellations: the original's references by default...
    cancel = testapp.post(f"/api/invoices/{override['id']}/cancel",
                          headers=api_headers(token), status=200).json
    assert ref_of(cancel["id"]) == ("991-12345-67", "PO-4711")
    # ...or a given override (e.g. the correcting office)
    cancel = testapp.post_json(f"/api/invoices/{inherited['id']}/cancel",
                               {"buyer_reference": "992-1-11"},
                               headers=api_headers(token), status=200).json
    assert ref_of(cancel["id"])[0] == "992-1-11"


def test_reference_placeholders(testapp, client_payload):
    """::buyer_reference:: / ::order_reference:: substitute the values the
    invoice is issued with - including an INHERITED client default (the
    resolution runs before the substitution); empty on plain invoices."""
    token = login(testapp)
    client = einvoice_client(testapp, token, client_payload, email="a@example.org")
    prose = {"footer": "Ref ::buyer_reference:: / Bestellung ::order_reference::"}
    plain = testapp.post_json(
        "/api/invoices", gbrief_payload(client["id"], amount_desc="A",
                                        order_reference="PO-1", **prose),
        headers=api_headers(token), status=201).json
    assert plain["footer"] == "Ref  / Bestellung "
    enable_einvoice(testapp, token)
    issued = testapp.post_json(
        "/api/invoices", gbrief_payload(client["id"], amount_desc="A",
                                        order_reference="PO-1", **prose),
        headers=api_headers(token), status=201).json
    assert issued["footer"] == f"Ref {client['buyer_reference']} / Bestellung PO-1"


def test_draft_inherits_the_buyer_reference_at_issue(testapp, client_payload):
    """A draft without its own buyer reference takes the client's default
    as it is when the draft is ISSUED, not when it was saved."""
    token = login(testapp)
    enable_einvoice(testapp, token)
    client = einvoice_client(testapp, token, client_payload, email="a@example.org")
    draft = testapp.post_json(
        "/api/invoices/drafts", gbrief_payload(client["id"], amount_desc="A"),
        headers=api_headers(token), status=201).json
    assert draft["buyer_reference"] is None
    testapp.put_json(f"/api/clients/{client['id']}",
                     dict(client_payload, email="a@example.org",
                          buyer_reference="SPAETER-1"),
                     headers=api_headers(token), status=200)
    issued = testapp.post_json(f"/api/invoices/{draft['id']}/issue", {},
                               headers=api_headers(token), status=200).json
    assert issued["buyer_reference"] == "SPAETER-1"


@pytest.mark.parametrize("template_id", ["gbrief2", "scrlttr2", "html5008", "htmlnova"])
def test_xml_text_is_plain_whatever_the_template(testapp, client_payload, template_id):
    """BT-20 (payment terms, the only PROSE field in the XML) carries the
    text without its inline formatting - the PDF shows the formatting,
    the XML the same words. No template's own markup (LaTeX commands,
    HTML tags or entities) can reach the XML: it is built from the stored
    values, never from template output. Item names are not formatted by
    any template, so BT-153 keeps them verbatim - identical to the PDF."""
    if template_id.startswith("html"):
        pytest.importorskip("weasyprint")
    token = login(testapp)
    enable_einvoice(testapp, token)
    client = einvoice_client(testapp, token, client_payload)
    terms = ("Bitte **sofort** zahlen: *50 %* & ++<b>{x}</b>++ \\* `\\textbf{y}` $_#~^\n"
             "->[Danke]{.large}<-\n[Kleingedrucktes]{.small}")
    desc = "Item **as typed** & <i>"
    created = testapp.post_json(
        "/api/invoices",
        invoice_payload(client["id"], template_id=template_id, payment_terms=terms,
                        amount="0", vat_perc=None,
                        items=[{"desc": desc, "amount": "10.00", "vat_perc": "19.00"}]),
        headers=api_headers(token), status=201,
    ).json
    raw = testapp.get(f"/api/invoices/{created['id']}/einvoice", status=200).body
    root = ElementTree.fromstring(raw)
    assert root.findtext(".//ram:SpecifiedTradePaymentTerms/ram:Description", namespaces=NS) == (
        "Bitte sofort zahlen: 50 % & <b>{x}</b> * \\textbf{y} $_#~^\nDanke\nKleingedrucktes")
    assert root.findtext(".//ram:SpecifiedTradeProduct/ram:Name", namespaces=NS) == desc
    # nothing a template engine generates: no LaTeX wrappers or escapes,
    # no HTML tags of our own, no double-escaped entities
    for marker in (b"\\textbf{s", b"\\emph", b"\\underline", b"\\texttt", b"\\&", b"\\%",
                   b"\\large", b"\\small", b"\\centering", b"\\parbox",
                   b"<strong>", b"<em>", b"<u>", b"<code>", b"<span", b"&amp;amp;", b"&amp;lt;",
                   b"&nbsp;"):
        assert marker not in raw, marker


def test_reverse_charge_category_and_reason(testapp, client_payload):
    token = login(testapp)
    enable_einvoice(testapp, token)
    client = einvoice_client(
        testapp, token,
        dict(client_payload, name="Café Liégeois", country_id="FR",
             vat_id="FR12345678901"),
    )
    created = testapp.post_json(
        "/api/invoices",
        gbrief_payload(client["id"], vat_treatment="reverse_charge",
                       vat_perc=None, amount_desc="Beratung"),
        headers=api_headers(token), status=201,
    ).json
    root = xml_of(testapp, created["id"])
    tax = root.find(".//ram:ApplicableHeaderTradeSettlement/ram:ApplicableTradeTax", NS)
    assert tax.findtext("ram:CategoryCode", namespaces=NS) == "AE"
    assert tax.findtext("ram:ExemptionReason", namespaces=NS)
    assert tax.findtext("ram:CalculatedAmount", namespaces=NS) == "0.00"
    # buyer VAT id travels (reverse charge demands both parties')
    assert "FR12345678901" in {
        e.text for e in root.findall(".//ram:SpecifiedTaxRegistration/ram:ID", NS)
    }
