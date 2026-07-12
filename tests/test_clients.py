from .conftest import api_headers, login


def test_client_crud_and_isolation(testapp, client_payload):
    token = login(testapp, "alice")

    created = testapp.post_json(
        "/api/clients", client_payload, headers=api_headers(token), status=201
    ).json
    assert created["name_full"] == "ACME Corp"
    assert created["country"]["id"] == "DE"
    client_id = created["id"]

    listed = testapp.get("/api/clients", status=200).json
    assert [c["id"] for c in listed] == [client_id]

    updated = testapp.put_json(
        f"/api/clients/{client_id}",
        dict(client_payload, city="Bremen"),
        headers=api_headers(token),
        status=200,
    ).json
    assert updated["city"] == "Bremen"

    # another user must not see or touch alice's client
    token_bob = login(testapp, "bobby")
    assert testapp.get("/api/clients", status=200).json == []
    testapp.get(f"/api/clients/{client_id}", status=404)
    testapp.put_json(
        f"/api/clients/{client_id}",
        dict(client_payload, city="Oslo"),
        headers=api_headers(token_bob),
        status=404,
    )
    testapp.delete(
        f"/api/clients/{client_id}", headers=api_headers(token_bob), status=404
    )

    # back to alice: delete works while no invoices exist
    token = login(testapp, "alice")
    testapp.delete(f"/api/clients/{client_id}", headers=api_headers(token), status=204)
    assert testapp.get("/api/clients", status=200).json == []


def test_client_validation(testapp):
    token = login(testapp)
    res = testapp.post_json(
        "/api/clients",
        {"name": "", "country_id": "XX"},
        headers=api_headers(token),
        status=422,
    ).json
    assert "errors" in res
    assert "name" in res["errors"]
    assert "country_id" in res["errors"]
    assert "street" in res["errors"]


def test_client_internal_comment(testapp, client_payload):
    """clients.comment (renamed from gen1's "notes"): the same IMS-only
    internal note invoices and presets carry - stored, dumped, never
    anywhere near a document."""
    token = login(testapp)
    created = testapp.post_json(
        "/api/clients",
        dict(client_payload, comment="zahlt gern zu spaet - vorher anrufen"),
        headers=api_headers(token), status=201,
    ).json
    assert created["comment"] == "zahlt gern zu spaet - vorher anrufen"

    # the old field name is gone from the API surface
    assert "notes" not in created
    testapp.post_json(
        "/api/clients", dict(client_payload, name="Other", notes="nope"),
        headers=api_headers(token), status=422,
    )
