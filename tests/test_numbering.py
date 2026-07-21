"""Numbering integrity: no duplicate invoice numbers, no gaps.

These tests pin the exact failure modes gen1 worried about: a number being
allocated, the invoice failing, and the number counting as used (gap); the
same number being handed out twice (duplicate); lost updates on periodics;
double cancellations.
"""

import threading
from base64 import b64decode
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import create_engine, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import NullPool

from ims.models import Client, Invoice, Periodic, User
from ims.models.user import utcnow
from ims.plugins import INVOICE_TEMPLATES, PluginError, load_builtin_plugins
from ims.plugins.invoice_templates.simple_text import SimpleText
from ims.services import issuing

from .conftest import api_headers, invoice_payload, login

YY = date.today().strftime("%y")


class _FailingTemplate(SimpleText):
    id = "t-fail01"
    name = "Always fails"

    def render(self, ctx):
        raise PluginError("boom")


@pytest.fixture
def failing_template():
    load_builtin_plugins()
    plugin = _FailingTemplate()
    INVOICE_TEMPLATES[plugin.id] = plugin
    yield
    del INVOICE_TEMPLATES[plugin.id]


def _create_client(testapp, token, payload):
    return testapp.post_json(
        "/api/clients", payload, headers=api_headers(token), status=201
    ).json["id"]


def test_preview_consumes_no_number(testapp, client_payload):
    token = login(testapp)
    client_id = _create_client(testapp, token, client_payload)

    for _ in range(3):  # previews, as many as you like
        preview = testapp.post_json(
            "/api/invoices/preview",
            invoice_payload(client_id),
            headers=api_headers(token),
            status=200,
        ).json
        # the preview already shows the number the invoice WOULD get
        assert f"{YY}-00001" in b64decode(preview["final"]).decode()

    created = testapp.post_json(
        "/api/invoices", invoice_payload(client_id), headers=api_headers(token), status=201
    ).json
    assert created["number"] == f"{YY}-00001"


def test_failed_issuance_leaves_no_gap(testapp, client_payload, failing_template):
    """The gen1 nightmare scenario: a number is allocated, rendering blows
    up, no invoice comes out - the number must NOT count as used."""
    token = login(testapp)
    client_id = _create_client(testapp, token, client_payload)

    first = testapp.post_json(
        "/api/invoices", invoice_payload(client_id), headers=api_headers(token), status=201
    ).json
    assert first["number"] == f"{YY}-00001"

    # rendering fails AFTER the sequence position was claimed; the 409
    # response aborts the transaction, which returns the position
    res = testapp.post_json(
        "/api/invoices",
        invoice_payload(client_id, template_id="t-fail01"),
        headers=api_headers(token),
        status=409,
    ).json
    assert res["error"] == "boom"

    second = testapp.post_json(
        "/api/invoices", invoice_payload(client_id), headers=api_headers(token), status=201
    ).json
    assert second["number"] == f"{YY}-00002"  # no gap


def test_deleted_last_number_is_reused(testapp, client_payload):
    token = login(testapp)
    client_id = _create_client(testapp, token, client_payload)

    testapp.post_json(
        "/api/invoices", invoice_payload(client_id), headers=api_headers(token), status=201
    )
    second = testapp.post_json(
        "/api/invoices", invoice_payload(client_id), headers=api_headers(token), status=201
    ).json
    assert second["number"] == f"{YY}-00002"

    testapp.delete(
        f"/api/invoices/{second['id']}", headers=api_headers(token), status=204
    )
    replacement = testapp.post_json(
        "/api/invoices", invoice_payload(client_id), headers=api_headers(token), status=201
    ).json
    assert replacement["number"] == f"{YY}-00002"  # reused, no gap


def test_number_year_prefix_follows_business_year():
    """The year part of a number comes from the business year, not the
    calendar year of the issue date. With a calendar prefix (gen1), any
    business year not starting Jan 1 collides annually: the Apr-Mar year
    2025/26 issues 26-00001 in January and the next window issues
    26-00001 again in May."""
    from ims.plugins.number_generators import YearBase64Fibonacci, YearPaddedSequence

    ctx = {
        "invoice": {
            "businessyear_start": date(2025, 4, 1),
            "client": {"name_full": "ACME"},
        }
    }
    assert YearPaddedSequence().gen_nr(0, ctx) == "25-00001"
    assert YearBase64Fibonacci().gen_nr(0, ctx).startswith("25-")


def test_number_generator_inversion_round_trips():
    """seq_of is the exact inverse of gen_nr for every shipped generator;
    the Fibonacci inverse ignores the one-way client-hash segment."""
    from ims.plugins.number_generators import (
        YearBase64Fibonacci,
        YearPaddedSequence,
        YearPrimeSequence,
    )

    ctx = {
        "invoice": {
            "businessyear_start": date(2025, 4, 1),
            "client": {"name_full": "ACME"},
        }
    }
    for gen in (YearPaddedSequence(), YearBase64Fibonacci(), YearPrimeSequence()):
        for seq in range(0, 25):
            assert gen.seq_of(gen.gen_nr(seq, ctx)) == seq


def test_prime_generator_emits_primes():
    """YearPrimeSequence prints the position-th prime, first invoice = 2,
    with no client field; the inverse rejects a non-prime token."""
    from ims.plugins.number_generators import YearPrimeSequence

    ctx = {
        "invoice": {
            "businessyear_start": date(2025, 4, 1),
            "client": {"name_full": "ACME"},
        }
    }
    gen = YearPrimeSequence()
    assert [gen.gen_nr(s, ctx) for s in range(6)] == [
        "25-2", "25-3", "25-5", "25-7", "25-11", "25-13",
    ]
    with pytest.raises(ValueError):
        gen.seq_of("25-4")


def test_invoice_can_only_be_cancelled_once_even_in_a_race(
    testapp, db, client_payload
):
    """Two concurrent cancel requests can both pass the application-level
    check; the unique constraint on cancels_id stops the second insert."""
    token = login(testapp)
    client_id = _create_client(testapp, token, client_payload)
    original = testapp.post_json(
        "/api/invoices", invoice_payload(client_id), headers=api_headers(token), status=201
    ).json

    def two_cancellations(dbsession):
        for _ in range(2):
            dbsession.add(
                Invoice(
                    user_id=original["user_id"],
                    client_id=client_id,
                    template_id="3460dc0e",
                    amount=Decimal("-100.00"),
                    date_issued=utcnow(),
                    draft=False,
                    cancels_id=original["id"],
                )
            )
        dbsession.flush()

    with pytest.raises(IntegrityError):
        db(two_cancellations)


def test_periodic_claim_rejects_lost_update(testapp, db, settings, client_payload):
    """A plain `times_issued += 1` would let two racing requests bill the
    same period twice; the conditional UPDATE claims exactly one run.
    The concurrent writer must use its own connection - an ORM UPDATE on
    the same session would synchronize the in-memory object and hide the
    staleness this test is about."""
    from .test_periodics import _seed_periodic

    periodic_id, _, _ = _seed_periodic(db, testapp, client_payload, "alice")

    def stale_claim(dbsession):
        periodic = dbsession.get(Periodic, periodic_id)
        expected = periodic.times_issued
        # a truly concurrent writer advances the counter and commits
        engine = create_engine(settings["sqlalchemy.url"], poolclass=NullPool)
        try:
            with engine.begin() as conn:
                conn.execute(
                    update(Periodic)
                    .where(Periodic.id == periodic_id)
                    .values(times_issued=expected + 1)
                )
        finally:
            engine.dispose()
        # our claim is based on the stale value and must fail
        return issuing.claim_periodic_run(dbsession, periodic)

    assert db(stale_claim) is False


def test_concurrent_issuing_yields_distinct_consecutive_numbers(
    testapp, settings, client_payload
):
    """Two transactions issuing at the same time serialize on the counter
    row: both succeed, with distinct, consecutive numbers - the race that
    would reuse a sequence position in gen1's count-based scheme."""
    token = login(testapp)
    client_id = _create_client(testapp, token, client_payload)
    # first invoice via the API, so the counter row exists for the race
    testapp.post_json(
        "/api/invoices", invoice_payload(client_id), headers=api_headers(token), status=201
    )

    barrier = threading.Barrier(2)
    results: list = [None, None]

    def worker(idx: int):
        engine = create_engine(
            settings["sqlalchemy.url"],
            poolclass=NullPool,
            connect_args={"timeout": 15},
        )
        try:
            with sessionmaker(engine)() as dbsession:
                user = dbsession.execute(
                    select(User).where(User.username == "alice")
                ).scalar_one()
                client = dbsession.get(Client, client_id)
                invoice = Invoice(
                    user_id=user.id,
                    client_id=client_id,
                    template_id="3460dc0e",
                    amount=Decimal("10.00"),
                    vat_perc=Decimal("19.00"),
                    date_issued=utcnow(),
                    date_service_start=date.today(),
                    date_service_end=date.today(),
                    draft=False,
                    body="race",
                )
                barrier.wait(timeout=10)
                issuing.issue(dbsession, user, client, invoice)
                dbsession.add(invoice)
                dbsession.commit()
                results[idx] = invoice.number
        except Exception as exc:  # surfaced via the assertion below
            results[idx] = exc
        finally:
            engine.dispose()

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)

    assert results == [f"{YY}-00002", f"{YY}-00003"] or results == [
        f"{YY}-00003",
        f"{YY}-00002",
    ], results


def test_businessyear_start_for_boundaries():
    user = User(username="x", password_hash="x")
    user.date_businessyear_start = date(2020, 4, 1)
    assert user.businessyear_start_for(date(2026, 4, 1)) == date(2026, 4, 1)
    assert user.businessyear_start_for(date(2026, 3, 31)) == date(2025, 4, 1)
    assert user.businessyear_start_for(date(2020, 4, 1)) == date(2020, 4, 1)


def test_delete_follows_claim_order_not_date(testapp, client_payload):
    """date_issued is caller-chosen within the year, so the chronologically
    last invoice need not hold the last CLAIMED position. Deletion must
    release the highest position or the counter corrupts."""
    from datetime import date, timedelta

    token = login(testapp)
    client_id = testapp.post_json(
        "/api/clients", client_payload, headers=api_headers(token), status=201
    ).json["id"]
    today = date.today()
    # A claims position 1 with TODAY's date; B claims position 2 dated
    # EARLIER - chronologically A is the "last" invoice, by claim order B is
    a = testapp.post_json(
        "/api/invoices", invoice_payload(client_id, date_issued=today.isoformat()),
        headers=api_headers(token), status=201,
    ).json
    b = testapp.post_json(
        "/api/invoices",
        invoice_payload(client_id, date_issued=(today - timedelta(days=1)).isoformat()),
        headers=api_headers(token), status=201,
    ).json
    assert (a["seq_position"], b["seq_position"]) == (1, 2)

    # the date-wise last invoice is NOT deletable...
    res = testapp.delete(
        f"/api/invoices/{a['id']}", headers=api_headers(token), status=409
    ).json
    assert "last invoice" in res["error"]
    # ...the claim-wise last is, and its position is reused
    user = testapp.get("/api/user", headers=api_headers(token), status=200).json
    assert user["deletable_invoice"]["id"] == b["id"]
    testapp.delete(f"/api/invoices/{b['id']}", headers=api_headers(token), status=204)
    again = testapp.post_json(
        "/api/invoices", invoice_payload(client_id, date_issued=today.isoformat()),
        headers=api_headers(token), status=201,
    ).json
    assert again["number"] == b["number"]
