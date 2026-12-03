"""USt-IdNr. verification (BZSt eVatR qualified confirmation, § 18e
UStG). The BROWSER makes the outbound call and submits the raw BZSt
response; the endpoint under test only validates, evaluates and
archives - the suite never talks to the BZSt (and neither does the
server, ever)."""

from .conftest import api_headers, login

CLIENT = {
    "entity": 0, "name": "Café Liégeois SARL", "street": "Rue des Arts",
    "house_nr": "3", "zip_code": "75002", "city": "Paris",
    "country_id": "FR", "vat_id": "FR12345678901",
}


def _response(status="evatr-0000", **erg):
    data = {"id": "ev-123", "anfrageZeitpunkt": "2026-07-13T12:00:00",
            "status": status}
    data.update(erg)
    return data


def _client(testapp, token, **overrides):
    return testapp.post_json(
        "/api/clients", dict(CLIENT, **overrides),
        headers=api_headers(token), status=201,
    ).json


def test_verified_and_archived(testapp):
    token = login(testapp)
    client = _client(testapp, token)
    res = testapp.post_json(
        f"/api/clients/{client['id']}/vat-check",
        _response(ergFirmenname="A", ergStrasse="A", ergPlz="A", ergOrt="A"),
        headers=api_headers(token), status=200,
    ).json
    assert res["vat_check_status"] == "verified"
    assert res["vat_check_at"]
    assert res["vat_check_result"]["id"] == "ev-123"


def test_mismatch_is_unverified(testapp):
    token = login(testapp)
    client = _client(testapp, token)
    res = testapp.post_json(
        f"/api/clients/{client['id']}/vat-check",
        _response(ergFirmenname="A", ergStrasse="B", ergPlz="A", ergOrt="A"),
        headers=api_headers(token), status=200,
    ).json
    assert res["vat_check_status"] == "unverified"
    assert res["vat_check_result"]["ergStrasse"] == "B"


def test_valid_with_special_case_is_not_failed(testapp):
    """evatr-2008 is a VALID answer ("gültig", with a special case for the
    qualified part) - it was missing from the valid set and archived as
    "failed"; the letters decide as for evatr-0000."""
    token = login(testapp)
    client = _client(testapp, token)
    res = testapp.post_json(
        f"/api/clients/{client['id']}/vat-check",
        _response(status="evatr-2008", ergFirmenname="A", ergStrasse="A",
                  ergPlz="A", ergOrt="A"),
        headers=api_headers(token), status=200,
    ).json
    assert res["vat_check_status"] == "verified"


def test_invalid_id_is_failed(testapp):
    token = login(testapp)
    client = _client(testapp, token)
    # evatr-2001 "not issued" is a verdict although the BZSt sends it
    # with HTTP 404 - classification goes by code, not HTTP status
    res = testapp.post_json(
        f"/api/clients/{client['id']}/vat-check", _response(status="evatr-2001"),
        headers=api_headers(token), status=200,
    ).json
    assert res["vat_check_status"] == "failed"


def test_implausible_payloads_are_rejected(testapp):
    """Nothing implausible gets archived as § 18e documentation: the
    endpoint accepts only flat scalar objects with an evatr-* status
    and A-D match letters, within a size bound."""
    token = login(testapp)
    client = _client(testapp, token)
    url = f"/api/clients/{client['id']}/vat-check"
    headers = api_headers(token)
    for bad in (
        [],                                        # not an object
        {},                                        # no status
        {"status": "definitely-not-evatr"},        # wrong status shape
        _response(ergOrt="Z"),                     # letter outside A-D
        _response(nested={"a": 1}),                # non-scalar value
        _response(blob="x" * 9000),                # over the size cap
    ):
        testapp.post_json(url, bad, headers=headers, status=422)
    fetched = testapp.get(f"/api/clients/{client['id']}", status=200).json
    assert fetched["vat_check_status"] is None
    assert fetched["vat_check_result"] is None


def test_guards(testapp):
    token = login(testapp)
    # no VAT id on the client
    bare = _client(testapp, token, name="Ohne", vat_id=None)
    res = testapp.post_json(
        f"/api/clients/{bare['id']}/vat-check", _response(),
        headers=api_headers(token), status=422,
    ).json
    assert "vat_id" in res["errors"]
    # German ids cannot be confirmed via eVatR
    de = _client(testapp, token, name="Inland", country_id="DE",
                 vat_id="DE812345678")
    res = testapp.post_json(
        f"/api/clients/{de['id']}/vat-check", _response(),
        headers=api_headers(token), status=422,
    ).json
    assert "foreign" in res["errors"]["vat_id"][0]


def test_edits_reset_the_verification(testapp):
    token = login(testapp)
    client = _client(testapp, token)
    testapp.post_json(
        f"/api/clients/{client['id']}/vat-check",
        _response(ergFirmenname="A", ergStrasse="A", ergPlz="A", ergOrt="A"),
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


def test_vat_ids_are_stored_canonical(testapp):
    """VAT ids are stored without separators, upper-cased, however typed
    (clients and the user's own); the KU-IdNr keeps its hyphen."""
    token = login(testapp)
    client = _client(testapp, token, vat_id=" fr 12.345-678/901 ")
    assert client["vat_id"] == "FR12345678901"
    from .test_settings import _current_settings

    body = _current_settings(testapp)
    body["vat_id"] = "de 123 456 789"
    me = testapp.put_json("/api/user", body, headers=api_headers(token), status=200).json
    assert me["vat_id"] == "DE123456789"


def test_reformatted_same_id_keeps_the_verification(testapp):
    """Re-entering the SAME id in another format is not an edit of an
    attested fact: it canonicalizes to the stored value, so the
    verification survives."""
    token = login(testapp)
    client = _client(testapp, token)
    testapp.post_json(
        f"/api/clients/{client['id']}/vat-check",
        _response(ergFirmenname="A", ergStrasse="A", ergPlz="A", ergOrt="A"),
        headers=api_headers(token), status=200,
    )
    updated = testapp.put_json(
        f"/api/clients/{client['id']}", dict(CLIENT, vat_id="fr 123 456 789 01"),
        headers=api_headers(token), status=200,
    ).json
    assert updated["vat_id"] == "FR12345678901"
    assert updated["vat_check_status"] == "verified"


def test_unconfirmed_details_are_not_verified(testapp):
    """"verified" needs every compared detail confirmed (A). Not disclosed
    by the member state (D) or not requested (C) means the authority
    confirmed nothing about name/address - a separate "valid" state."""
    token = login(testapp)
    client = _client(testapp, token)
    for letters in ({"ergFirmenname": "D", "ergStrasse": "D", "ergPlz": "D", "ergOrt": "D"},
                    {"ergFirmenname": "A", "ergStrasse": "C", "ergPlz": "A", "ergOrt": "A"},
                    {}):
        res = testapp.post_json(
            f"/api/clients/{client['id']}/vat-check", _response(**letters),
            headers=api_headers(token), status=200,
        ).json
        assert res["vat_check_status"] == "valid", letters


def test_answers_without_verdict_store_nothing(testapp):
    """Malformed query, own-id problem, quota and service failure say
    nothing about the queried id: 422 naming the category, and a stored
    verdict survives (they were archived as "failed" before)."""
    token = login(testapp)
    client = _client(testapp, token)
    testapp.post_json(
        f"/api/clients/{client['id']}/vat-check",
        _response(ergFirmenname="A", ergStrasse="A", ergPlz="A", ergOrt="A"),
        headers=api_headers(token), status=200,
    )
    cases = {"evatr-0005": "malformed", "evatr-2003": "malformed",
             "evatr-0004": "own_id", "evatr-0008": "quota",
             "evatr-1004": "unavailable", "evatr-9999": "unavailable"}
    for code, category in cases.items():
        res = testapp.post_json(
            f"/api/clients/{client['id']}/vat-check", _response(status=code),
            headers=api_headers(token), status=422,
        ).json
        assert res["evatr"] == category and res["evatr_status"] == code
    stored = testapp.get(f"/api/clients/{client['id']}", status=200).json
    assert stored["vat_check_status"] == "verified"


SWISS = dict(CLIENT, name="Muster AG", city="Zürich", zip_code="8001",
             country_id="CH", vat_id="CHE-123.456.789 MWST")


def _uid(number="CHE123456789", **answer):
    return dict({"service": "uid-ch", "vatNumber": number}, **answer)


def test_swiss_ids_go_to_the_uid_register(testapp):
    """CHE ids are checked against the Swiss UID register: an active VAT
    number is "valid" (the register compares no name/address, so never
    "verified"), an inactive one "failed". The stored canonical id keeps
    its MWST suffix; the register input is CHE + 9 digits."""
    token = login(testapp)
    client = _client(testapp, token, **{k: SWISS[k] for k in ("name", "city", "zip_code", "country_id", "vat_id")})
    assert client["vat_id"] == "CHE123456789MWST"
    url = f"/api/clients/{client['id']}/vat-check"
    res = testapp.post_json(url, _uid(result=True), headers=api_headers(token), status=200).json
    assert res["vat_check_status"] == "valid"
    assert res["vat_check_result"]["service"] == "uid-ch"
    res = testapp.post_json(url, _uid(result=False), headers=api_headers(token), status=200).json
    assert res["vat_check_status"] == "failed"


def test_swiss_check_needs_no_own_vat_id(testapp):
    """Only the BZSt route authenticates with the user's own USt-IdNr."""
    from .test_settings import _current_settings

    token = login(testapp)
    body = _current_settings(testapp)
    body["vat_id"] = None
    testapp.put_json("/api/user", body, headers=api_headers(token), status=200)
    client = _client(testapp, token, country_id="CH", vat_id="CHE123456789")
    testapp.post_json(f"/api/clients/{client['id']}/vat-check", _uid(result=True),
                      headers=api_headers(token), status=200)


def test_swiss_faults_and_foreign_answers_store_nothing(testapp):
    token = login(testapp)
    client = _client(testapp, token, country_id="CH", vat_id="CHE123456789")
    url = f"/api/clients/{client['id']}/vat-check"
    # SOAP faults are no verdict
    res = testapp.post_json(url, _uid(fault="Data_validation_failed"),
                            headers=api_headers(token), status=422).json
    assert res["evatr"] == "malformed"
    res = testapp.post_json(url, _uid(fault="Service unavailable"),
                            headers=api_headers(token), status=422).json
    assert res["evatr"] == "unavailable"
    # an answer for ANOTHER number, an eVatR-shaped answer, extra keys
    for bad in (_uid("CHE999888777", result=True), _response(),
                dict(_uid(result=True), extra="x")):
        testapp.post_json(url, bad, headers=api_headers(token), status=422)
    stored = testapp.get(f"/api/clients/{client['id']}", status=200).json
    assert stored["vat_check_status"] is None
