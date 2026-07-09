"""Zahlungsziel: the user's default payment term resolves each invoice's
stored due date; explicit overrides win; cancellations owe nothing."""

from base64 import b64decode
from datetime import date, timedelta

from .conftest import api_headers, invoice_payload, login
from .test_settings import _current_settings


def _create_client(testapp, token, payload):
    return testapp.post_json(
        "/api/clients", payload, headers=api_headers(token), status=201
    ).json["id"]


def test_due_date_defaults_to_profile_payment_term(testapp, client_payload):
    token = login(testapp)
    client_id = _create_client(testapp, token, client_payload)

    # profile default is 14 days
    created = testapp.post_json(
        "/api/invoices", invoice_payload(client_id), headers=api_headers(token), status=201
    ).json
    issued = date.fromisoformat(created["date_issued"][:10])
    assert created["date_due"] == (issued + timedelta(days=14)).isoformat()
    # the rendered document states the due date (alice invoices in de_DE)
    # the l10n baseline wording, with ::date_due:: resolved - assert
    # against the catalog, wording is free
    from babel.dates import format_date
    from ims.l10n import document_string
    text = b64decode(created["final"]).decode()
    expected = document_string("prose_default.payment_terms", "de").replace(
        "::date_due::",
        format_date(date.fromisoformat(created["date_due"]), format="medium", locale="de_DE"),
    )
    assert expected in text
    assert "::date_due::" not in text

    # changing the profile default applies to the next invoice
    body = _current_settings(testapp)
    body["default_payment_days"] = 30
    updated = testapp.put_json(
        "/api/user", body, headers=api_headers(token), status=200
    ).json
    assert updated["default_payment_days"] == 30

    second = testapp.post_json(
        "/api/invoices", invoice_payload(client_id), headers=api_headers(token), status=201
    ).json
    issued = date.fromisoformat(second["date_issued"][:10])
    assert second["date_due"] == (issued + timedelta(days=30)).isoformat()


def test_due_date_override_wins(testapp, client_payload):
    token = login(testapp)
    client_id = _create_client(testapp, token, client_payload)
    due = (date.today() + timedelta(days=5)).isoformat()
    created = testapp.post_json(
        "/api/invoices",
        invoice_payload(client_id, date_due=due),
        headers=api_headers(token),
        status=201,
    ).json
    assert created["date_due"] == due


def test_due_date_before_issue_date_rejected(testapp, client_payload):
    token = login(testapp)
    client_id = _create_client(testapp, token, client_payload)
    res = testapp.post_json(
        "/api/invoices",
        invoice_payload(client_id, date_due=(date.today() - timedelta(days=1)).isoformat()),
        headers=api_headers(token),
        status=422,
    ).json
    assert "date_due" in res["errors"]


def test_payment_days_range_validated(testapp):
    token = login(testapp)
    body = _current_settings(testapp)
    body["default_payment_days"] = 9999
    res = testapp.put_json("/api/user", body, headers=api_headers(token), status=422).json
    assert "default_payment_days" in res["errors"]


def test_invoice_without_any_due_date(testapp, client_payload):
    """with_due_date=false issues an invoice that deliberately states no
    due date; templates check and omit the notice, and the invoice can
    never become overdue (date_due stays NULL)."""
    token = login(testapp)
    client_id = _create_client(testapp, token, client_payload)
    created = testapp.post_json(
        "/api/invoices",
        invoice_payload(client_id, with_due_date=False, date_due=None),
        headers=api_headers(token),
        status=201,
    ).json
    assert created["date_due"] is None
    # no due date -> the no-due wording (never the ::date_due:: variant)
    from ims.l10n import document_string
    assert created["payment_terms"] == document_string(
        "prose_default.payment_terms_no_due", "de"
    )

    # contradiction: no due date wanted, but a date supplied
    res = testapp.post_json(
        "/api/invoices",
        invoice_payload(
            client_id,
            with_due_date=False,
            date_due=(date.today() + timedelta(days=5)).isoformat(),
        ),
        headers=api_headers(token),
        status=422,
    ).json
    assert "date_due" in res["errors"]


def test_user_default_due_notice(testapp, client_payload):
    """default_due_notice=false makes 'no due date' the profile default;
    an explicit with_due_date=true still wins per invoice."""
    token = login(testapp)
    client_id = _create_client(testapp, token, client_payload)
    body = _current_settings(testapp)
    body["default_due_notice"] = False
    updated = testapp.put_json(
        "/api/user", body, headers=api_headers(token), status=200
    ).json
    assert updated["default_due_notice"] is False

    # payload leaves the decision to the profile default
    created = testapp.post_json(
        "/api/invoices",
        invoice_payload(client_id, with_due_date=None, date_due=None),
        headers=api_headers(token),
        status=201,
    ).json
    assert created["date_due"] is None

    # per-invoice override back to a due date
    created = testapp.post_json(
        "/api/invoices",
        invoice_payload(client_id, with_due_date=True, date_due=None),
        headers=api_headers(token),
        status=201,
    ).json
    issued = date.fromisoformat(created["date_issued"][:10])
    assert created["date_due"] == (issued + timedelta(days=14)).isoformat()


def test_cancellation_has_no_due_date(testapp, client_payload):
    token = login(testapp)
    client_id = _create_client(testapp, token, client_payload)
    created = testapp.post_json(
        "/api/invoices", invoice_payload(client_id), headers=api_headers(token), status=201
    ).json
    cancellation = testapp.post(
        f"/api/invoices/{created['id']}/cancel", headers=api_headers(token), status=200
    ).json
    assert cancellation["date_due"] is None
    # semantic, not wording: no due date -> no payment-terms prose at all
    assert testapp.get(
        f"/api/invoices/{cancellation['id']}", status=200
    ).json["payment_terms"] is None

def test_date_due_placeholder(testapp, client_payload):
    """::date_due:: resolves AFTER the due-date resolution, formatted for
    the invoice locale; empty when the invoice states no due date."""
    token = login(testapp)
    client_id = testapp.post_json(
        "/api/clients", client_payload, headers=api_headers(token), status=201
    ).json["id"]

    created = testapp.post_json(
        "/api/invoices",
        invoice_payload(
            client_id,
            date_issued="2026-07-06", date_due="2026-07-20",
            body="Zahlbar bis spätestens ::date_due::.",
        ),
        headers=api_headers(token), status=201,
    ).json
    # alice's invoice locale is de_DE -> Babel medium format
    assert created["body"] == "Zahlbar bis spätestens 20.07.2026."

    no_due = testapp.post_json(
        "/api/invoices",
        invoice_payload(
            client_id,
            with_due_date=False,
            body="Frist: ::date_due::",
        ),
        headers=api_headers(token), status=201,
    ).json
    assert no_due["body"] == "Frist: "
    assert no_due["date_due"] is None


def test_deselected_payment_terms_suppresses_fallback(testapp, client_payload):
    """EMPTY STRING = deliberately none (form deselect): no baseline
    fallback even though a due date exists; None keeps the fallback."""
    token = login(testapp)
    client_id = _create_client(testapp, token, client_payload)
    created = testapp.post_json(
        "/api/invoices",
        invoice_payload(client_id, payment_terms=""),
        headers=api_headers(token), status=201,
    ).json
    assert created["date_due"] is not None
    assert not created["payment_terms"]
    from ims.l10n import document_string
    text = b64decode(created["final"]).decode()
    prefix = document_string("prose_default.payment_terms", "de").split("::")[0].strip()
    assert prefix not in text
