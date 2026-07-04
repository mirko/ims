"""Business-year arithmetic with arbitrary anchors.

Every day must belong to exactly one business year, and the window bounds
used by the numbering counter must agree with businessyear_start_for -
including around Feb 29, where naive `+1 year` arithmetic (dateutil clamps
to Feb 28) ends a window one day before the anniversary in the year the
leap day returns.
"""

from datetime import date, timedelta

import pytest
from sqlalchemy import select

from ims.models import Invoice, User
from ims.models.user import utcnow

from .conftest import api_headers, invoice_payload, login
from .test_settings import _current_settings

THIS_YEAR = date.today().year


def _user_with_anchor(anchor: date) -> User:
    return User(username="probe", password_hash="x", date_businessyear_start=anchor)


@pytest.mark.parametrize(
    "anchor",
    [
        date(2020, 1, 1),
        date(2020, 6, 15),
        date(2020, 4, 1),
        date(2020, 12, 31),
        date(2023, 2, 28),
        date(2021, 3, 1),
        date(2024, 2, 29),  # legacy leap-day anchor (new ones are rejected)
    ],
)
def test_every_day_belongs_to_exactly_one_business_year(anchor):
    user = _user_with_anchor(anchor)
    assert user.businessyear_start_for(anchor) == anchor
    prev_start = anchor
    for i in range(1, 366 * 5):
        day = anchor + timedelta(days=i)
        start = user.businessyear_start_for(day)
        nxt = user.businessyear_start_after(start)
        # the day lies inside the window derived from its own start
        assert start <= day < nxt, (day, start, nxt)
        # windows are contiguous: a new start is exactly the previous end
        if start != prev_start:
            assert start == user.businessyear_start_after(prev_start)
            prev_start = start


def test_leap_day_anchor_clamps_and_recovers():
    user = _user_with_anchor(date(2024, 2, 29))
    # non-leap years: anniversary falls back to Feb 28
    assert user.businessyear_start_for(date(2025, 2, 27)) == date(2024, 2, 29)
    assert user.businessyear_start_for(date(2025, 2, 28)) == date(2025, 2, 28)
    # the day that was inconsistent under relativedelta arithmetic: 2028 is
    # a leap year again, so its anniversary is Feb 29 and Feb 28 still
    # belongs to the year begun 2027-02-28
    assert user.businessyear_start_for(date(2028, 2, 28)) == date(2027, 2, 28)
    assert user.businessyear_start_after(date(2027, 2, 28)) == date(2028, 2, 29)
    assert user.businessyear_start_for(date(2028, 2, 29)) == date(2028, 2, 29)


def test_feb29_anchor_rejected(testapp):
    token = login(testapp)
    body = _current_settings(testapp)
    body["date_businessyear_start"] = "2024-02-29"
    res = testapp.put_json("/api/user", body, headers=api_headers(token), status=422).json
    assert "date_businessyear_start" in res["errors"]


def test_user_dump_includes_businessyear_bounds(testapp):
    login(testapp)
    user = testapp.get("/api/user", status=200).json
    assert user["date_current_businessyear_start"] == f"{THIS_YEAR}-01-01"
    assert user["date_next_businessyear_start"] == f"{THIS_YEAR + 1}-01-01"


def test_date_issued_must_lie_in_current_business_year(testapp, client_payload):
    token = login(testapp)
    client_id = testapp.post_json(
        "/api/clients", client_payload, headers=api_headers(token), status=201
    ).json["id"]

    # previous business year: denied (a gen1 decision, now enforced)
    res = testapp.post_json(
        "/api/invoices",
        invoice_payload(client_id, date_issued=f"{THIS_YEAR - 1}-12-31"),
        headers=api_headers(token),
        status=422,
    ).json
    assert "date_issued" in res["errors"]

    # next business year: denied (protects the numbering counter windows)
    res = testapp.post_json(
        "/api/invoices",
        invoice_payload(client_id, date_issued=f"{THIS_YEAR + 1}-01-01"),
        headers=api_headers(token),
        status=422,
    ).json
    assert "date_issued" in res["errors"]

    # boundaries of the current window are fine
    testapp.post_json(
        "/api/invoices",
        invoice_payload(client_id, date_issued=f"{THIS_YEAR}-01-01"),
        headers=api_headers(token),
        status=201,
    )
    testapp.post_json(
        "/api/invoices",
        invoice_payload(client_id, date_issued=f"{THIS_YEAR}-12-31"),
        headers=api_headers(token),
        status=201,
    )


def test_cancellation_only_year_does_not_freeze_settings(testapp, db, client_payload):
    """gen1's freeze looked at effective invoices across all time plus the
    date of the last invoice of any kind: cancelling a PREVIOUS year's
    invoice froze the new year's settings although nothing effective was
    issued in it. The scoped check must not."""
    token = login(testapp)
    client_id = testapp.post_json(
        "/api/clients", client_payload, headers=api_headers(token), status=201
    ).json["id"]

    def seed_old_invoices(dbsession):
        alice = dbsession.execute(
            select(User).where(User.username == "alice")
        ).scalar_one()
        for i, number in enumerate(["OLD-1", "OLD-2"], start=1):
            dbsession.add(
                Invoice(
                    user_id=alice.id,
                    client_id=client_id,
                    template_id="3460dc0e",
                    number=number,
                    amount=100,
                    date_issued=utcnow().replace(year=THIS_YEAR - 1),
                    date_service_start=date(THIS_YEAR - 1, 1, 1),
                    date_service_end=date(THIS_YEAR - 1, 1, 31),
                    draft=False,
                )
            )
        dbsession.flush()
        return [
            row
            for row in dbsession.execute(
                select(Invoice.id).where(Invoice.user_id == alice.id)
            ).scalars()
        ]

    old_ids = db(seed_old_invoices)

    # cancel one old invoice; the cancellation is dated NOW (current year)
    testapp.post(
        f"/api/invoices/{old_ids[0]}/cancel", headers=api_headers(token), status=200
    )

    # the current business year contains only that cancellation - the
    # business-essential settings must still be editable
    body = _current_settings(testapp)
    body["currency"] = "USD"
    testapp.put_json("/api/user", body, headers=api_headers(token), status=200)


def test_full_cancellation_reopens_settings(testapp, client_payload):
    """The gen1 repair flow: issue, notice a config mistake, cancel
    everything, fix the settings, reissue."""
    token = login(testapp)
    client_id = testapp.post_json(
        "/api/clients", client_payload, headers=api_headers(token), status=201
    ).json["id"]
    created = testapp.post_json(
        "/api/invoices", invoice_payload(client_id), headers=api_headers(token), status=201
    ).json

    # active year: essentials frozen
    body = _current_settings(testapp)
    body["currency"] = "USD"
    testapp.put_json("/api/user", body, headers=api_headers(token), status=422)

    # cancel the only invoice -> nothing effective left -> editable again
    testapp.post(
        f"/api/invoices/{created['id']}/cancel", headers=api_headers(token), status=200
    )
    body = _current_settings(testapp)
    body["currency"] = "USD"
    updated = testapp.put_json(
        "/api/user", body, headers=api_headers(token), status=200
    ).json
    assert updated["currency"] == "USD"
