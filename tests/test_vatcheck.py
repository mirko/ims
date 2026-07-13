"""USt-IdNr. verification (BZSt eVatR qualified confirmation, § 18e
UStG). Strictly offline: the single outbound call is monkeypatched -
the suite must never talk to the BZSt."""

from ims.services import vatcheck

from .conftest import api_headers, login

CLIENT = {
    "entity": 0, "name": "Café Liégeois SARL", "street": "Rue des Arts",
    "house_nr": "3", "zip_code": "75002", "city": "Paris",
    "country_id": "FR", "vat_id": "FR12345678901",
}


def _mock(monkeypatch, status="evatr-0000", **erg):
    calls = []

    def fake(payload):
        calls.append(payload)
        data = {"id": "ev-123", "anfrageZeitpunkt": "2026-07-13T12:00:00",
                "status": status}
        data.update(erg)
        return 200, data

    monkeypatch.setattr(vatcheck, "evatr_request", fake)
    return calls


def _client(testapp, token, **overrides):
    return testapp.post_json(
        "/api/clients", dict(CLIENT, **overrides),
        headers=api_headers(token), status=201,
    ).json


def test_verified_and_archived(testapp, monkeypatch):
    token = login(testapp)
    client = _client(testapp, token)
    calls = _mock(monkeypatch, ergFirmenname="A", ergStrasse="A",
                  ergPlz="A", ergOrt="A")
    res = testapp.post_json(
        f"/api/clients/{client['id']}/vat-check", {},
        headers=api_headers(token), status=200,
    ).json
    assert res["vat_check_status"] == "verified"
    assert res["vat_check_at"]
    assert res["vat_check_result"]["id"] == "ev-123"
    # the qualified query carried the stored client data + requester id
    assert calls[0]["angefragteUstid"] == "FR12345678901"
    assert calls[0]["anfragendeUstid"] == "DE123456789"
    assert calls[0]["firmenname"] == "Café Liégeois SARL"
    assert calls[0]["ort"] == "Paris"


def test_mismatch_is_unverified(testapp, monkeypatch):
    token = login(testapp)
    client = _client(testapp, token)
    _mock(monkeypatch, ergFirmenname="A", ergStrasse="B", ergPlz="A",
          ergOrt="A")
    res = testapp.post_json(
        f"/api/clients/{client['id']}/vat-check", {},
        headers=api_headers(token), status=200,
    ).json
    assert res["vat_check_status"] == "unverified"
    assert res["vat_check_result"]["ergStrasse"] == "B"


def test_invalid_id_is_failed(testapp, monkeypatch):
    token = login(testapp)
    client = _client(testapp, token)
    _mock(monkeypatch, status="evatr-0005")
    res = testapp.post_json(
        f"/api/clients/{client['id']}/vat-check", {},
        headers=api_headers(token), status=200,
    ).json
    assert res["vat_check_status"] == "failed"


def test_transport_failure_stores_no_verdict(testapp, monkeypatch):
    token = login(testapp)
    client = _client(testapp, token)

    def down(payload):
        raise vatcheck.VatCheckError("BZSt not reachable: timeout")

    monkeypatch.setattr(vatcheck, "evatr_request", down)
    testapp.post_json(
        f"/api/clients/{client['id']}/vat-check", {},
        headers=api_headers(token), status=502,
    )
    fetched = testapp.get(f"/api/clients/{client['id']}", status=200).json
    assert fetched["vat_check_status"] is None


def test_guards(testapp, monkeypatch):
    token = login(testapp)
    # no VAT id on the client
    bare = _client(testapp, token, name="Ohne", vat_id=None)
    res = testapp.post_json(
        f"/api/clients/{bare['id']}/vat-check", {},
        headers=api_headers(token), status=422,
    ).json
    assert "vat_id" in res["errors"]
    # German ids cannot be confirmed via eVatR
    de = _client(testapp, token, name="Inland", country_id="DE",
                 vat_id="DE812345678")
    res = testapp.post_json(
        f"/api/clients/{de['id']}/vat-check", {},
        headers=api_headers(token), status=422,
    ).json
    assert "foreign" in res["errors"]["vat_id"][0]


def test_edits_reset_the_verification(testapp, monkeypatch):
    token = login(testapp)
    client = _client(testapp, token)
    _mock(monkeypatch, ergFirmenname="A", ergStrasse="A", ergPlz="A",
          ergOrt="A")
    testapp.post_json(
        f"/api/clients/{client['id']}/vat-check", {},
        headers=api_headers(token), status=200,
    )
    # an unrelated edit keeps the proof
    updated = testapp.put_json(
        f"/api/clients/{client['id']}", dict(CLIENT, phone="+33 1 2345"),
        headers=api_headers(token), status=200,
    ).json
    assert updated["vat_check_status"] == "verified"
    # editing an attested fact voids it
    updated = testapp.put_json(
        f"/api/clients/{client['id']}", dict(CLIENT, city="Lyon"),
        headers=api_headers(token), status=200,
    ).json
    assert updated["vat_check_status"] is None
    assert updated["vat_check_result"] is None
