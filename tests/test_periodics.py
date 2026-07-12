"""Periodic invoices: per-user isolation and the issue flow."""

from datetime import date
from decimal import Decimal

from dateutil.relativedelta import relativedelta
from sqlalchemy import select

from ims.models import Invoice, Periodic, User

from .conftest import api_headers, login, invoice_payload


def _seed_periodic(db, testapp, client_payload, username="alice"):
    """Create a client (via API) and a draft template invoice + periodic
    (via DB - periodics have no create endpoint, as in gen1)."""
    token = login(testapp, username)
    client_id = testapp.post_json(
        "/api/clients", client_payload, headers=api_headers(token), status=201
    ).json["id"]

    date_first = date.today() - relativedelta(months=2)

    def create(dbsession):
        user = dbsession.execute(
            select(User).where(User.username == username)
        ).scalar_one()
        template = Invoice(
            user_id=user.id,
            client_id=client_id,
            template_id="3460dc0e",
            amount=Decimal("42.00"),
            vat_perc=Decimal("19.00"),
            vat_treatment="standard",
            body="Monthly retainer for ::client_name::",
            draft=True,
        )
        dbsession.add(template)
        dbsession.flush()
        periodic = Periodic(
            user_id=user.id,
            name="Retainer",
            template_id=template.id,
            interval=1,
            date_first=date_first,
            times_issued=0,
            pre_post=False,
        )
        dbsession.add(periodic)
        dbsession.flush()
        return periodic.id

    return db(create), date_first, token


def test_periodics_are_isolated_per_user(testapp, db, client_payload):
    periodic_id, _, _ = _seed_periodic(db, testapp, client_payload, "alice")

    token = login(testapp, "alice")
    listed = testapp.get("/api/periodics", status=200).json
    assert [p["id"] for p in listed] == [periodic_id]
    assert listed[0]["date_issue"] is not None  # due

    token_bob = login(testapp, "bobby")
    assert testapp.get("/api/periodics", status=200).json == []
    testapp.post(
        f"/api/periodics/{periodic_id}/issue",
        headers=api_headers(token_bob),
        status=404,
    )


def test_periodic_issue_flow(testapp, db, client_payload):
    periodic_id, date_first, _ = _seed_periodic(db, testapp, client_payload, "alice")

    token = login(testapp, "alice")
    res = testapp.post(
        f"/api/periodics/{periodic_id}/issue", headers=api_headers(token), status=200
    ).json

    assert res["periodic"]["times_issued"] == 1
    invoice = res["invoice"]
    assert invoice["number"]
    assert invoice["amount"] == "42.00"
    # the service period comes from the schedule, not from the template
    assert invoice["date_service_start"] == date_first.isoformat()
    assert (
        invoice["date_service_end"]
        == (date_first + relativedelta(months=1)).isoformat()
    )
    # placeholder substituted from the template body
    assert "ACME Corp" in invoice["body"]

    # the issued invoice shows up in the year listing; the draft template
    # invoice does not
    listing = testapp.get("/api/invoices", status=200).json
    assert [i["id"] for i in listing["invoices"]] == [invoice["id"]]


def _make_draft(testapp, token, client_id, **overrides):
    payload = invoice_payload(client_id)
    payload.update(overrides)
    return testapp.post_json(
        "/api/invoices/drafts", payload, headers=api_headers(token), status=201
    ).json


def test_periodic_crud_and_schedule_freeze(testapp, client_payload):
    token = login(testapp)
    client_id = testapp.post_json(
        "/api/clients", client_payload, headers=api_headers(token), status=201
    ).json["id"]
    draft = _make_draft(testapp, token, client_id)

    body = {"name": "Hosting monatlich", "template_id": draft["id"],
            "interval": 1, "date_first": "2026-06-01"}
    created = testapp.post_json(
        "/api/periodics", body, headers=api_headers(token), status=201
    ).json
    assert created["times_issued"] == 0
    assert created["template"]["id"] == draft["id"]

    # a second periodic cannot claim the same draft
    res = testapp.post_json(
        "/api/periodics", dict(body, name="Doppelt"),
        headers=api_headers(token), status=422,
    ).json
    assert "template_id" in res["errors"]

    # rename works any time
    testapp.put_json(
        f"/api/periodics/{created['id']}", dict(body, name="Hosting"),
        headers=api_headers(token), status=200,
    )

    # issue once (due since 2026-06/07), then the schedule freezes
    issued = testapp.post_json(
        f"/api/periodics/{created['id']}/issue", {}, headers=api_headers(token), status=200
    ).json
    assert issued["periodic"]["times_issued"] == 1
    res = testapp.put_json(
        f"/api/periodics/{created['id']}", dict(body, name="Hosting", interval=3),
        headers=api_headers(token), status=422,
    ).json
    assert "interval" in res["errors"]

    # stop = delete; the draft is released and deletable again
    testapp.delete(f"/api/periodics/{created['id']}", headers=api_headers(token), status=204)
    testapp.delete(f"/api/invoices/{draft['id']}", headers=api_headers(token), status=204)


def test_periodic_template_draft_is_protected(testapp, client_payload):
    token = login(testapp)
    client_id = testapp.post_json(
        "/api/clients", client_payload, headers=api_headers(token), status=201
    ).json["id"]
    draft = _make_draft(testapp, token, client_id)
    testapp.post_json(
        "/api/periodics",
        {"name": "Wartung", "template_id": draft["id"], "interval": 1,
         "date_first": "2026-06-01"},
        headers=api_headers(token), status=201,
    )

    # neither manually issuable (would consume the template) nor deletable
    res = testapp.post_json(
        f"/api/invoices/{draft['id']}/issue", {}, headers=api_headers(token), status=409
    ).json
    assert "Wartung" in res["error"]
    testapp.delete(f"/api/invoices/{draft['id']}", headers=api_headers(token), status=409)

    # and the listing says so
    drafts = testapp.get("/api/invoices/drafts", status=200).json
    assert drafts[0]["periodic_name"] == "Wartung"


def test_periodic_rejects_unsuitable_templates(testapp, client_payload):
    token = login(testapp)
    client_id = testapp.post_json(
        "/api/clients", client_payload, headers=api_headers(token), status=201
    ).json["id"]

    # items are unsupported by decision
    with_items = _make_draft(testapp, token, client_id, items=[
        {"desc": "A", "amount": "10.00", "vat_perc": "19.00"},
    ])
    res = testapp.post_json(
        "/api/periodics",
        {"name": "X", "template_id": with_items["id"], "interval": 1,
         "date_first": "2026-06-01"},
        headers=api_headers(token), status=422,
    ).json
    assert "items" in res["errors"]["template_id"][0]

    # incomplete drafts (no client) are rejected with the missing parts
    empty = testapp.post_json(
        "/api/invoices/drafts", {}, headers=api_headers(token), status=201
    ).json
    res = testapp.post_json(
        "/api/periodics",
        {"name": "Y", "template_id": empty["id"], "interval": 1,
         "date_first": "2026-06-01"},
        headers=api_headers(token), status=422,
    ).json
    assert "client" in res["errors"]["template_id"][0]

    # an issued invoice is no template either
    final = testapp.post_json(
        "/api/invoices", invoice_payload(client_id), headers=api_headers(token), status=201
    ).json
    res = testapp.post_json(
        "/api/periodics",
        {"name": "Z", "template_id": final["id"], "interval": 1,
         "date_first": "2026-06-01"},
        headers=api_headers(token), status=422,
    ).json
    assert "drafts" in res["errors"]["template_id"][0]


def test_periodic_issue_copies_payment_terms(testapp, client_payload):
    token = login(testapp)
    client_id = testapp.post_json(
        "/api/clients", client_payload, headers=api_headers(token), status=201
    ).json["id"]
    draft = _make_draft(
        testapp, token, client_id,
        payment_terms="Zahlbar bis ::date_due:: wie vereinbart.",
    )
    created = testapp.post_json(
        "/api/periodics",
        {"name": "Mit Zahlungsziel", "template_id": draft["id"], "interval": 1,
         "date_first": "2026-06-01"},
        headers=api_headers(token), status=201,
    ).json
    issued = testapp.post_json(
        f"/api/periodics/{created['id']}/issue", {}, headers=api_headers(token), status=200
    ).json["invoice"]
    assert issued["payment_terms"].startswith("Zahlbar bis ")
    assert "::date_due::" not in issued["payment_terms"]


def test_periodic_internal_comment(testapp, client_payload):
    """periodics.comment: the same IMS-only internal note as everywhere
    else - and, like the name, editable even while the schedule is
    frozen (it is bookkeeping, not schedule)."""
    token = login(testapp)
    client_id = testapp.post_json(
        "/api/clients", client_payload, headers=api_headers(token), status=201
    ).json["id"]
    draft = _make_draft(testapp, token, client_id)
    body = {"name": "Wartung", "template_id": draft["id"],
            "interval": 1, "date_first": "2026-06-01",
            "comment": "Vertrag laeuft Ende 2026 aus"}
    created = testapp.post_json(
        "/api/periodics", body, headers=api_headers(token), status=201
    ).json
    assert created["comment"] == "Vertrag laeuft Ende 2026 aus"

    # the schedule freezes after the first issue - the note must not
    testapp.post_json(
        f"/api/periodics/{created['id']}/issue", {},
        headers=api_headers(token), status=200,
    )
    updated = testapp.put_json(
        f"/api/periodics/{created['id']}",
        dict(body, comment="gekuendigt zum 31.12."),
        headers=api_headers(token), status=200,
    ).json
    assert updated["comment"] == "gekuendigt zum 31.12."
