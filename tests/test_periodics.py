"""Periodic invoices: per-user isolation and the issue flow."""

from datetime import date
from decimal import Decimal

from dateutil.relativedelta import relativedelta
from sqlalchemy import select

from ims.models import Invoice, Periodic, User

from .conftest import api_headers, login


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
