from .conftest import api_headers, csrf_token_from, login


def test_login_logout_flow(testapp):
    page = testapp.get("/login", status=200)
    token = csrf_token_from(page)

    # wrong password
    res = testapp.post(
        "/login",
        {"username": "alice", "password": "wrong", "csrf_token": token},
        status=403,
    )
    assert "Login failed" in res.text

    # correct password redirects to the dashboard
    res = testapp.post(
        "/login",
        {"username": "alice", "password": "test-password-123", "csrf_token": token},
        status=302,
    )
    assert res.location.endswith("/dashboard")
    testapp.get("/dashboard", status=200)


def test_unconfigured_user_lands_on_settings(testapp):
    page = testapp.get("/login", status=200)
    res = testapp.post(
        "/login",
        {
            "username": "newbie",
            "password": "test-password-123",
            "csrf_token": csrf_token_from(page),
        },
        status=302,
    )
    assert res.location.endswith("/settings")


def test_pages_require_login(testapp):
    res = testapp.get("/dashboard", status=302)
    assert res.location.endswith("/login")


def test_api_requires_login(testapp):
    res = testapp.get("/api/clients", status=403)
    assert res.json == {"error": "forbidden"}


def test_api_mutations_require_csrf(testapp, client_payload):
    login(testapp)
    testapp.post_json("/api/clients", client_payload, status=400)  # no token


def test_login_requires_csrf(testapp):
    testapp.post(
        "/login", {"username": "alice", "password": "test-password-123"}, status=400
    )


def test_unconfigured_user_cannot_reach_invoice_creation(testapp, client_payload):
    """The issuing pipeline blocks unconfigured profiles with 409 anyway;
    the form page must not let them fill everything in first."""
    from datetime import date

    login(testapp, "newbie")
    res = testapp.get("/invoices/new", status=302)
    assert res.location.endswith("/settings")

    # and the API stays the authority: nothing is ever persisted
    page = testapp.get("/settings", status=200)
    token = csrf_token_from(page)
    client = testapp.post_json(
        "/api/clients", client_payload, headers=api_headers(token), status=201
    ).json
    today = date.today().isoformat()
    res = testapp.post_json(
        "/api/invoices",
        {
            "client_id": client["id"], "template_id": "3460dc0e",
            "vat_treatment": "standard", "date_issued": today,
            "date_service_start": today, "date_service_end": today,
            "amount": "100.00", "vat_perc": "19.00", "items": [],
        },
        headers=api_headers(token),
        status=409,
    ).json
    assert "not fully configured" in res["error"]
    assert testapp.get("/api/invoices", status=200).json["invoices"] == []


def test_login_lockout_after_repeated_failures(testapp):
    """Five consecutive failures lock the account name for a while; the
    right password is refused too until the lockout expires."""
    from .conftest import PASSWORD, csrf_token_from

    for _ in range(5):
        page = testapp.get("/login")
        testapp.post(
            "/login",
            {"username": "alice", "password": "wrong",
             "csrf_token": csrf_token_from(page)},
            status=403,
        )
    page = testapp.get("/login")
    res = testapp.post(
        "/login",
        {"username": "alice", "password": PASSWORD,
         "csrf_token": csrf_token_from(page)},
        status=429,
    )
    assert "Too many failed attempts" in res.text

    # other accounts are unaffected (throttle is per username)
    page = testapp.get("/login")
    testapp.post(
        "/login",
        {"username": "bobby", "password": PASSWORD,
         "csrf_token": csrf_token_from(page)},
        status=302,
    )
