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
