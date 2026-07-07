"""Bank details: IBAN/BIC validation, normalization, rendering."""

from base64 import b64decode

from .conftest import api_headers, invoice_payload, login
from .test_settings import _current_settings


def test_iban_validated_normalized_and_rendered(testapp, client_payload):
    token = login(testapp)
    body = _current_settings(testapp)
    body["bank_name"] = "Musterbank"
    body["iban"] = "de89 3704 0044 0532 0130 00"  # spaces + lowercase
    body["bic"] = "cobadeffxxx"
    updated = testapp.put_json("/api/user", body, headers=api_headers(token), status=200).json
    assert updated["iban"] == "DE89370400440532013000"
    assert updated["bic"] == "COBADEFFXXX"

    client = testapp.post_json(
        "/api/clients", client_payload, headers=api_headers(token), status=201
    ).json
    created = testapp.post_json(
        "/api/invoices", invoice_payload(client["id"]),
        headers=api_headers(token), status=201,
    ).json
    # whole lines, not substrings: a trim_blocks bug once glued the bank
    # name to the IBAN label ("Bank: MusterbankIBAN: ...") and substring
    # assertions still passed
    from ims.l10n import document_string
    lines = b64decode(created["final"]).decode().splitlines()
    # labels come from the catalog (free wording) - values are the contract
    assert f"{document_string('doc_label.bank', 'de')}: Musterbank" in lines
    assert f"{document_string('doc_label.iban', 'de')}: DE89370400440532013000" in lines
    assert f"{document_string('doc_label.bic', 'de')}: COBADEFFXXX" in lines


def test_invalid_iban_and_bic_rejected(testapp):
    token = login(testapp)
    body = _current_settings(testapp)
    body["iban"] = "DE89370400440532013001"  # checksum broken
    res = testapp.put_json("/api/user", body, headers=api_headers(token), status=422).json
    assert "iban" in res["errors"]
    body = _current_settings(testapp)
    body["bic"] = "NOPE"
    res = testapp.put_json("/api/user", body, headers=api_headers(token), status=422).json
    assert "bic" in res["errors"]
