from datetime import date

from .conftest import api_headers, invoice_payload, login


def _current_settings(testapp) -> dict:
    user = testapp.get("/api/user", status=200).json
    return {
        "username": user["username"],
        "entity": user["entity"],
        "name": user["name"],
        "name_first": user["name_first"],
        "street": user["street"],
        "house_nr": user["house_nr"],
        "zip_code": user["zip_code"],
        "city": user["city"],
        "country_id": user["country_id"],
        "email": user["email"],
        "taxation_basis": user["taxation_basis"],
        "www": user["www"],
        "phone": user["phone"],
        "mobile": user["mobile"],
        "tax_number": user["tax_number"],
        "vat_id": user["vat_id"],
        "ku_id": user["ku_id"],
        "bank_name": user["bank_name"],
        "iban": user["iban"],
        "bic": user["bic"],
        "default_payment_days": user["default_payment_days"],
        "default_due_notice": user["default_due_notice"],
        "date_businessyear_start": user["date_businessyear_start"],
        "invoice_nr_generator_id": user["invoice_nr_generator_id"],
        "currency": user["currency"],
        "vats_id": user["vats_id"],
        "locale_invoices": user["locale_invoices"],
        "locale_interface": user["locale_interface"],
        "defaults": user["defaults"] or {},
    }


def test_update_settings(testapp):
    token = login(testapp)
    body = _current_settings(testapp)
    body["city"] = "Potsdam"
    body["defaults"] = {"template_id": "3460dc0e", "vat_incl": 1}
    updated = testapp.put_json(
        "/api/user", body, headers=api_headers(token), status=200
    ).json
    assert updated["city"] == "Potsdam"
    assert updated["defaults"]["vat_incl"] == 1
    assert updated["set_up"] is True


def test_password_change_validation(testapp):
    token = login(testapp)
    body = _current_settings(testapp)
    body["password"] = "new-password-1"
    body["password_2"] = "different"
    res = testapp.put_json("/api/user", body, headers=api_headers(token), status=422).json
    assert "password" in res["errors"]


def test_invalid_locale_rejected(testapp):
    token = login(testapp)
    body = _current_settings(testapp)
    body["locale_invoices"] = "not_a_locale"
    res = testapp.put_json("/api/user", body, headers=api_headers(token), status=422).json
    assert "locale_invoices" in res["errors"]


def test_essentials_frozen_in_active_business_year(testapp, client_payload):
    token = login(testapp)
    client_id = testapp.post_json(
        "/api/clients", client_payload, headers=api_headers(token), status=201
    ).json["id"]
    testapp.post_json(
        "/api/invoices", invoice_payload(client_id), headers=api_headers(token), status=201
    )

    body = _current_settings(testapp)
    body["currency"] = "USD"
    res = testapp.put_json("/api/user", body, headers=api_headers(token), status=422).json
    assert "currency" in res["errors"]

    # non-frozen fields still work
    body = _current_settings(testapp)
    body["city"] = "Frankfurt"
    testapp.put_json("/api/user", body, headers=api_headers(token), status=200)

    # bank data and payment terms are deliberately NOT frozen: they only
    # affect future invoices (the settings page keeps them outside the
    # disabled fieldset for the same reason)
    body = _current_settings(testapp)
    body["iban"] = "DE02120300000000202051"
    body["bank_name"] = "Neue Bank"
    body["default_payment_days"] = 30
    body["default_due_notice"] = False
    updated = testapp.put_json("/api/user", body, headers=api_headers(token), status=200).json
    assert updated["iban"] == "DE02120300000000202051"
    assert updated["default_payment_days"] == 30


def test_username_uniqueness(testapp):
    token = login(testapp)
    body = _current_settings(testapp)
    body["username"] = "bobby"
    res = testapp.put_json("/api/user", body, headers=api_headers(token), status=422).json
    assert "username" in res["errors"]


def test_refdata(testapp):
    login(testapp)
    refdata = testapp.get("/api/refdata", status=200).json
    for key in (
        "countries",
        "currencies",
        "vat_rates",
        "locales",
        "vat_treatments",
        "number_generators",
        "placeholders",
        "invoice_templates",
    ):
        assert refdata[key], key
    assert any(t["id"] == "gbrief2" for t in refdata["invoice_templates"])


def test_system_url_navbar_link(tmp_path):
    """The navbar's "System" link exists exactly when the deployment sets
    ims.system_url (the OpenWrt package points it at LuCI); IMS itself
    stays deployment-agnostic - no OS detection."""
    import transaction
    from webtest import TestApp

    from ims import main
    from ims.models import Base, get_engine, get_session_factory, get_tm_session

    from .conftest import PASSWORD, make_user

    def build(extra):
        settings = {
            "sqlalchemy.url": f"sqlite:///{tmp_path}/{len(extra)}.sqlite",
            "auth.secret": "s", "session.secret": "s", **extra,
        }
        app = main({}, **settings)
        engine = get_engine(settings)
        Base.metadata.create_all(engine)
        factory = get_session_factory(engine)
        with transaction.manager:
            get_tm_session(factory, transaction.manager).add(make_user("alice"))
        return TestApp(app)

    for extra, expected in (({}, False),
                            ({"ims.system_url": "//luci/"}, True)):
        client = build(extra)
        page = client.get("/login", status=200)
        token = client.post(
            "/login",
            {"username": "alice", "password": PASSWORD,
             "csrf_token": __import__("re").search(
                 r'name="csrf_token" value="([^"]+)"', page.text).group(1)},
            status=302,
        )
        html = client.get("/invoices", status=200).text
        assert ('href="//luci/"' in html) is expected


def test_system_url_port_pair_renders_client_side_link(tmp_path):
    """The "8080,8443" form renders a data-ports anchor that app.js
    resolves against the browser's own scheme/host - the server cannot
    know what name or address the client used."""
    import re

    import transaction
    from webtest import TestApp

    from ims import main
    from ims.models import Base, get_engine, get_session_factory, get_tm_session

    from .conftest import PASSWORD, make_user

    settings = {
        "sqlalchemy.url": f"sqlite:///{tmp_path}/pp.sqlite",
        "auth.secret": "s", "session.secret": "s",
        "ims.system_url": "8080,8443",
    }
    app = main({}, **settings)
    engine = get_engine(settings)
    Base.metadata.create_all(engine)
    factory = get_session_factory(engine)
    with transaction.manager:
        get_tm_session(factory, transaction.manager).add(make_user("alice"))
    client = TestApp(app)
    page = client.get("/login", status=200)
    client.post(
        "/login",
        {"username": "alice", "password": PASSWORD,
         "csrf_token": re.search(
             r'name="csrf_token" value="([^"]+)"', page.text).group(1)},
        status=302,
    )
    html = client.get("/invoices", status=200).text
    assert 'id="system_link"' in html
    assert 'data-ports="8080,8443"' in html
