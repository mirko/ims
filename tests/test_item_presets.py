"""Item presets and invoice item-table headers: CRUD, normalization,
freezing onto invoices, header-row rendering, and the cancellation rule
(no item lines, but the per-rate VAT breakdown stays - § 31 Abs. 5 UStDV
scope, see VAT.md)."""

from base64 import b64decode

from ims.l10n import document_string

from .conftest import api_headers, invoice_payload, login


def _preset_payload(**overrides):
    payload = {
        "name": "Beratungsstunde",
        "language": "de",
        "desc": "Beratung ::client_name::",
        "amount": "120.00",
        "gross": False,
        "vat_perc": "19.00",
        "headers": {"quantity": "Std.", "desc": "Leistung"},
        "quantities": True,
    }
    payload.update(overrides)
    return payload


def test_item_preset_crud_and_normalization(testapp):
    token = login(testapp)

    created = testapp.post_json(
        "/api/item-presets", _preset_payload(), headers=api_headers(token), status=201
    ).json
    assert created["amount"] == "120.00"
    assert created["gross"] is False
    assert created["headers"]["desc"] == "Leistung"
    assert created["quantities"] is True

    # captions are trimmed and empties dropped (type identity is content)
    updated = testapp.put_json(
        f"/api/item-presets/{created['id']}",
        _preset_payload(headers={"desc": "  Leistung ", "amount": "Betrag"}),
        headers=api_headers(token), status=200,
    ).json
    assert updated["headers"] == {"desc": "Leistung"}

    # unknown caption keys are rejected (columns are fixed)
    res = testapp.post_json(
        "/api/item-presets",
        _preset_payload(name="anders", headers={"nope": "x"}),
        headers=api_headers(token), status=422,
    ).json
    assert "headers" in res["errors"]

    # duplicate name rejected, unknown language rejected
    testapp.post_json(
        "/api/item-presets", _preset_payload(), headers=api_headers(token), status=422
    )
    testapp.post_json(
        "/api/item-presets", _preset_payload(name="x", language="xx_YY"),
        headers=api_headers(token), status=422,
    )

    presets = testapp.get("/api/item-presets", headers=api_headers(token), status=200).json
    assert [p["name"] for p in presets] == ["Beratungsstunde"]

    testapp.delete(
        f"/api/item-presets/{created['id']}", headers=api_headers(token), status=204
    )
    assert testapp.get("/api/item-presets", headers=api_headers(token)).json == []


def test_item_headers_frozen_and_rendered(testapp, client_payload):
    token = login(testapp)
    client_id = testapp.post_json(
        "/api/clients", client_payload, headers=api_headers(token), status=201
    ).json["id"]

    created = testapp.post_json(
        "/api/invoices",
        invoice_payload(
            client_id, amount="0", vat_perc=None,
            item_headers={"desc": "SPALTE-LEISTUNG", "amount": " SPALTE-BETRAG "},
            items=[{"desc": "Beratung", "amount": "100.00", "vat_perc": "19.00"}],
        ),
        headers=api_headers(token), status=201,
    ).json
    # normalized (trimmed) and frozen on the invoice; the submitted
    # amount caption is accepted-and-dropped (static since 2026-07-16)
    assert created["item_headers"] == {"desc": "SPALTE-LEISTUNG"}
    text = b64decode(created["final"]).decode()
    assert "SPALTE-LEISTUNG" in text and "SPALTE-BETRAG" not in text
    # ... the amount column captions itself instead (no quantities -> price)
    from ims.l10n import document_string
    assert document_string("doc_label.column_price", "de") in text

    # unknown caption keys rejected on invoices too
    res = testapp.post_json(
        "/api/invoices",
        invoice_payload(client_id, amount="0", vat_perc=None,
                        item_headers={"total": "x"},
                        items=[{"desc": "A", "amount": "1.00", "vat_perc": "19.00"}]),
        headers=api_headers(token), status=422,
    ).json
    assert "item_headers" in res["errors"]

    # without items or headers nothing changes; all-empty captions load as None
    plain = testapp.post_json(
        "/api/invoices",
        invoice_payload(client_id, item_headers={"desc": "  "}),
        headers=api_headers(token), status=201,
    ).json
    assert plain["item_headers"] is None


def test_item_headers_roundtrip_on_drafts(testapp, client_payload):
    token = login(testapp)
    draft = testapp.post_json(
        "/api/invoices/drafts",
        {"item_headers": {"desc": "Leistung"},
         "items": [{"desc": "A", "amount": "10.00"}]},
        headers=api_headers(token), status=201,
    ).json
    assert draft["item_headers"] == {"desc": "Leistung"}


def test_cancellation_prints_no_item_lines_but_all_vat_rates(testapp, client_payload):
    """Cancellations reference the original (which carries the item detail,
    § 31 Abs. 5 UStDV); they print only the negated totals - and MUST keep
    the per-rate VAT breakdown, or a mixed-rate cancellation would state no
    VAT correction at all."""
    token = login(testapp)
    client_id = testapp.post_json(
        "/api/clients", client_payload, headers=api_headers(token), status=201
    ).json["id"]
    created = testapp.post_json(
        "/api/invoices",
        invoice_payload(
            client_id, amount="0", vat_perc=None,
            item_headers={"desc": "SPALTE-LEISTUNG", "amount": "SPALTE-BETRAG"},
            items=[
                {"desc": "POSTEN-EINS", "amount": "100.00", "vat_perc": "19.00"},
                {"desc": "POSTEN-ZWEI", "amount": "50.00", "vat_perc": "7.00"},
            ],
        ),
        headers=api_headers(token), status=201,
    ).json
    cancellation = testapp.post(
        f"/api/invoices/{created['id']}/cancel", headers=api_headers(token), status=200
    ).json
    # data keeps the items (amount derivation, future re-checks)
    assert len(cancellation["items"]) == 2
    assert cancellation["amount"] == "-150.00"
    text = b64decode(
        testapp.get(f"/api/invoices/{cancellation['id']}", status=200).json["final"]
    ).decode()
    # ...but the document lists neither item lines nor the header row
    assert "POSTEN-EINS" not in text
    assert "SPALTE-LEISTUNG" not in text
    # negated per-rate VAT stays visible (both rates), as does the total
    vat_label = document_string("doc_label.vat_added", "de")
    assert vat_label.format(perc="19") in text
    assert vat_label.format(perc="7") in text
    assert "-19,00" in text and "-3,50" in text
    assert "-172,50" in text  # gross total


def test_item_preset_internal_comment(testapp):
    """The internal note is catalog metadata: stored, dumped (the list
    shows it as the description line), never anywhere near a document."""
    token = login(testapp)
    created = testapp.post_json(
        "/api/item-presets",
        _preset_payload(comment="Satz 2026, mit K. abgestimmt"),
        headers=api_headers(token), status=201,
    ).json
    assert created["comment"] == "Satz 2026, mit K. abgestimmt"
    updated = testapp.put_json(
        f"/api/item-presets/{created['id']}",
        _preset_payload(comment=None),
        headers=api_headers(token), status=200,
    ).json
    assert updated["comment"] is None


def test_item_preset_unit_code(testapp):
    """Unit prefill (e-invoice BT-130): round-trips, validated against
    the mirrored Rec 20 list."""
    token = login(testapp)
    created = testapp.post_json(
        "/api/item-presets", _preset_payload(unit="HUR"),
        headers=api_headers(token), status=201,
    ).json
    assert created["unit"] == "HUR"
    res = testapp.post_json(
        "/api/item-presets", _preset_payload(name="Kaputt", unit="XXXX"),
        headers=api_headers(token), status=422,
    ).json
    assert "unit" in res["errors"]
