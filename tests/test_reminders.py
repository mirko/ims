"""Payment reminders (Zahlungserinnerung/Mahnung): remind_after
initialization (§ 271 / § 286 Abs. 3 BGB anchors), notice creation and
rendering, snooze/mute via PATCH, state guards, isolation.

Reminders are form-free by law - the preset NAME is the only escalation
notion, prose is transient (only the frozen PDF survives)."""

from base64 import b64decode
from datetime import date, timedelta

from .conftest import api_headers, invoice_payload, login


def _client(testapp, token, payload):
    return testapp.post_json(
        "/api/clients", payload, headers=api_headers(token), status=201
    ).json["id"]


def test_remind_after_initialization(testapp, client_payload):
    token = login(testapp)
    client_id = _client(testapp, token, client_payload)
    today = date.today()

    # with a due date: the printed deadline is the nag anchor
    dated = testapp.post_json(
        "/api/invoices", invoice_payload(client_id),
        headers=api_headers(token), status=201,
    ).json
    assert dated["remind_after"] == dated["date_due"]

    # without one: issue + 30 days (default begins at the latest there,
    # § 286 Abs. 3 BGB; due immediately per § 271) - NOT "never"
    undated = testapp.post_json(
        "/api/invoices", invoice_payload(client_id, with_due_date=False),
        headers=api_headers(token), status=201,
    ).json
    assert undated["date_due"] is None
    assert undated["remind_after"] == (today + timedelta(days=30)).isoformat()

    # cancellations chase nothing
    cancellation = testapp.post(
        f"/api/invoices/{dated['id']}/cancel", headers=api_headers(token), status=200
    ).json
    assert cancellation["remind_after"] is None


def test_notice_created_rendered_and_offer_snoozed(testapp, client_payload):
    token = login(testapp)
    client_id = _client(testapp, token, client_payload)
    inv = testapp.post_json(
        "/api/invoices", invoice_payload(client_id),
        headers=api_headers(token), status=201,
    ).json

    notice = testapp.post_json(
        f"/api/invoices/{inv['id']}/notices",
        # explicit body: the amount assertion must not depend on the
        # catalog baseline's free wording (wording-free convention)
        {"name": "1. Mahnung",
         "body": "Offen: ::amount_due:: (Leistung: ::service_period::)"},
        headers=api_headers(token), status=201,
    ).json
    assert notice["name"] == "1. Mahnung"

    # the rendered letter references the chased invoice (frame data, not
    # wording). No deadline concept: once overdue, payment is expected
    # immediately.
    full = testapp.get(
        f"/api/payment-notices/{notice['id']}", status=200
    ).json
    text = b64decode(full["final"]).decode()
    assert "1. Mahnung" in text
    assert inv["number"] in text
    # amount chased = the ORIGINAL gross, no interest, no fees
    assert "Offen: 119,00 EUR" in text
    # the chased invoice's service period substitutes too (same-day
    # period -> the single date, dd.MM.y like on the invoice)
    assert f"(Leistung: {date.today().strftime('%d.%m.%Y')})" in text

    # the invoice now carries the notice facts and a retreated offer
    inv2 = testapp.get(f"/api/invoices/{inv['id']}", status=200).json
    assert inv2["notice_count"] == 1
    assert inv2["last_notice_name"] == "1. Mahnung"
    assert inv2["remind_after"] > date.today().isoformat()
    assert [n["name"] for n in inv2["payment_notices"]] == ["1. Mahnung"]


def test_default_body_follows_the_due_date(testapp, client_payload):
    """The built-in body names the due date; on an invoice without one it
    printed "zum **** fällig" - the bold markers around the empty
    ::date_due::. Such invoices now get the variant without a due date
    (catalog wording, so the test only checks what must and must not
    appear)."""
    from babel.dates import format_date

    token = login(testapp)
    client_id = _client(testapp, token, client_payload)

    def letter(**overrides):
        inv = testapp.post_json(
            "/api/invoices", invoice_payload(client_id, **overrides),
            headers=api_headers(token), status=201,
        ).json
        notice = testapp.post_json(
            f"/api/invoices/{inv['id']}/notices", {"name": "Erinnerung"},
            headers=api_headers(token), status=201,
        ).json
        full = testapp.get(f"/api/payment-notices/{notice['id']}", status=200).json
        return inv, b64decode(full["final"]).decode()

    dated, text = letter()
    assert dated["date_due"]
    assert format_date(date.fromisoformat(dated["date_due"]), format="medium",
                       locale="de_DE") in text
    undated, text = letter(with_due_date=False)
    assert undated["date_due"] is None
    assert "****" not in text and "::" not in text


def test_reminder_reference_placeholders():
    """Reminders get the chased invoice's FROZEN e-invoice references
    (aligned with invoice prose); empty when it was no e-invoice."""
    from babel import Locale

    from ims.models import Client, Invoice, User
    from ims.services.reminders import placeholder_values

    user = User(username="u", password_hash="x", name="U", entity=0, currency="EUR")
    client = Client(name="C", entity=0, buyer_reference="CLIENT-NOW")
    loc = Locale.parse("de_DE")
    from decimal import Decimal

    def invoice(**refs):
        return Invoice(number="26-1", amount=Decimal("100"), vat_perc=Decimal("19"),
                       vat_treatment="standard", **refs)

    values = placeholder_values(user, client, invoice(buyer_reference="SENT-1",
                                                      order_reference="PO-9"), 0, loc)
    assert values["::buyer_reference::"] == "SENT-1"  # not the client's current
    assert values["::order_reference::"] == "PO-9"
    values = placeholder_values(user, client, invoice(), 0, loc)
    assert values["::buyer_reference::"] == "" and values["::order_reference::"] == ""


def test_notice_state_guards(testapp, client_payload):
    token = login(testapp)
    client_id = _client(testapp, token, client_payload)
    today = date.today().isoformat()

    # paid invoices are not chased
    paid = testapp.post_json(
        "/api/invoices", invoice_payload(client_id),
        headers=api_headers(token), status=201,
    ).json
    testapp.patch_json(
        f"/api/invoices/{paid['id']}", {"date_cleared": today},
        headers=api_headers(token), status=200,
    )
    res = testapp.post_json(
        f"/api/invoices/{paid['id']}/notices", {"name": "Mahnung"},
        headers=api_headers(token), status=409,
    ).json
    assert "paid" in res["error"]

    # neither are cancelled invoices nor cancellations themselves
    cancelled = testapp.post_json(
        "/api/invoices", invoice_payload(client_id),
        headers=api_headers(token), status=201,
    ).json
    cancellation = testapp.post(
        f"/api/invoices/{cancelled['id']}/cancel",
        headers=api_headers(token), status=200,
    ).json
    testapp.post_json(
        f"/api/invoices/{cancelled['id']}/notices", {"name": "Mahnung"},
        headers=api_headers(token), status=409,
    )
    testapp.post_json(
        f"/api/invoices/{cancellation['id']}/notices", {"name": "Mahnung"},
        headers=api_headers(token), status=409,
    )


def test_snooze_and_mute_via_patch(testapp, client_payload):
    token = login(testapp)
    client_id = _client(testapp, token, client_payload)
    inv = testapp.post_json(
        "/api/invoices", invoice_payload(client_id),
        headers=api_headers(token), status=201,
    ).json

    later = (date.today() + timedelta(days=10)).isoformat()
    snoozed = testapp.patch_json(
        f"/api/invoices/{inv['id']}", {"remind_after": later},
        headers=api_headers(token), status=200,
    ).json
    assert snoozed["remind_after"] == later

    muted = testapp.patch_json(
        f"/api/invoices/{inv['id']}", {"remind_after": None},
        headers=api_headers(token), status=200,
    ).json
    assert muted["remind_after"] is None

    testapp.patch_json(
        f"/api/invoices/{inv['id']}", {"remind_after": "nonsense"},
        headers=api_headers(token), status=422,
    )


def test_reminder_presets_flagged_and_isolated(testapp, client_payload):
    token = login(testapp)
    preset = testapp.post_json(
        "/api/text-presets",
        {"name": "1. Mahnung", "language": "de", "reminder": True,
         "strings": {"body": ["MAHN-MARKER ::invoice_number::"]}},
        headers=api_headers(token), status=201,
    ).json
    assert preset["reminder"] is True

    # prose from the dialog (prefilled from such a preset) flows through
    # rendering with the reminder placeholders substituted
    client_id = _client(testapp, token, client_payload)
    inv = testapp.post_json(
        "/api/invoices", invoice_payload(client_id),
        headers=api_headers(token), status=201,
    ).json
    notice = testapp.post_json(
        f"/api/invoices/{inv['id']}/notices",
        {"name": preset["name"], "body": "MAHN-MARKER ::invoice_number::"},
        headers=api_headers(token), status=201,
    ).json
    text = b64decode(
        testapp.get(f"/api/payment-notices/{notice['id']}", status=200).json["final"]
    ).decode()
    assert f"MAHN-MARKER {inv['number']}" in text

    # the reminder vocabulary is a superset of the invoice one where
    # knowable: name variants and the original's due date substitute too
    from babel.dates import format_date as _fd
    due = _fd(date.fromisoformat(inv["date_due"]), format="medium", locale="de_DE")
    n2 = testapp.post_json(
        f"/api/invoices/{inv['id']}/notices",
        {"name": "2. Mahnung",
         "body": "Sehr geehrte(r) ::client_name-first::, seit ::date_due:: offen; "
                 "bereits ::reminder_count:: Mal erinnert - dies ist Erinnerung "
                 "Nr. ::reminder_ordinal::. Netto ::amount_net::, brutto "
                 "::amount_gross::."},
        headers=api_headers(token), status=201,
    ).json
    text2 = b64decode(
        testapp.get(f"/api/payment-notices/{n2['id']}", status=200).json["final"]
    ).decode()
    assert f"seit {due} offen" in text2
    # names substitute too - the catalog default carries the ordinal, and
    # the STORED name must never contain a raw marker
    n3 = testapp.post_json(
        f"/api/invoices/{inv['id']}/notices",
        {"name": "Mahnung Nr. ::reminder_ordinal::"},
        headers=api_headers(token), status=201,
    ).json
    assert n3["name"] == "Mahnung Nr. 3"
    # one notice existed before this second one was written
    assert "bereits 1 Mal erinnert" in text2
    assert "Erinnerung Nr. 2" in text2
    assert "Netto 100,00 EUR, brutto 119,00 EUR" in text2
    assert "::client_name-first::" not in text2

    # cross-user isolation
    other = login(testapp, "bobby")
    testapp.get(
        f"/api/payment-notices/{notice['id']}",
        headers=api_headers(other), status=404,
    )
    testapp.post_json(
        f"/api/invoices/{inv['id']}/notices", {"name": "X"},
        headers=api_headers(other), status=404,
    )


def test_reminders_due_endpoint(testapp, client_payload, db):
    """The dashboard's overdue-payment cards: issued, unpaid, un-cancelled
    invoices whose offer has arrived. Muted, paid, and cancelled ones drop
    out."""
    from datetime import date, timedelta

    from ims.models import Invoice

    token = login(testapp)
    client_id = _client(testapp, token, client_payload)
    today = date.today()

    ids = []
    for _ in range(3):
        ids.append(testapp.post_json(
            "/api/invoices", invoice_payload(client_id),
            headers=api_headers(token), status=201,
        ).json["id"])

    # not due yet (remind_after in the future) -> not offered
    assert testapp.get("/api/invoices/reminders-due",
                       headers=api_headers(token), status=200).json == []

    # backdate all three into "due"
    def backdate(session):
        for iid in ids:
            session.get(Invoice, iid).remind_after = today - timedelta(days=1)
    db(backdate)
    due = testapp.get("/api/invoices/reminders-due",
                      headers=api_headers(token), status=200).json
    assert {i["id"] for i in due} == set(ids)

    # pay one, mute one -> both drop out, one remains
    testapp.patch_json(f"/api/invoices/{ids[0]}",
                       {"date_cleared": today.isoformat()},
                       headers=api_headers(token), status=200)
    testapp.patch_json(f"/api/invoices/{ids[1]}", {"remind_after": None},
                       headers=api_headers(token), status=200)
    due = testapp.get("/api/invoices/reminders-due",
                      headers=api_headers(token), status=200).json
    assert [i["id"] for i in due] == [ids[2]]


def test_notice_edit_and_delete(testapp, client_payload):
    """Re-authoring replaces the document in the same row (name, fresh
    render; letter date and history position stay); delete removes the
    notice. Both owner-scoped."""
    token = login(testapp)
    client_id = _client(testapp, token, client_payload)
    inv = testapp.post_json(
        "/api/invoices", invoice_payload(client_id),
        headers=api_headers(token), status=201,
    ).json
    first = testapp.post_json(
        f"/api/invoices/{inv['id']}/notices", {"name": "Zahlungserinnerung"},
        headers=api_headers(token), status=201,
    ).json
    second = testapp.post_json(
        f"/api/invoices/{inv['id']}/notices", {"name": "1. Mahnung"},
        headers=api_headers(token), status=201,
    ).json

    # re-author the FIRST notice: its history position (and therefore
    # ::reminder_ordinal::) stays 1, the letter date stays the original
    updated = testapp.put_json(
        f"/api/payment-notices/{first['id']}",
        {"name": "Erinnerung Nr. ::reminder_ordinal::",
         "body": "NEUER-TEXT fuer ::invoice_number::"},
        headers=api_headers(token), status=200,
    ).json
    assert updated["name"] == "Erinnerung Nr. 1"
    assert updated["date_created"] == first["date_created"]
    text = b64decode(
        testapp.get(f"/api/payment-notices/{first['id']}", status=200).json["final"]
    ).decode()
    assert f"NEUER-TEXT fuer {inv['number']}" in text

    # delete the second; the invoice's notice facts follow
    testapp.delete(
        f"/api/payment-notices/{second['id']}",
        headers=api_headers(token), status=204,
    )
    inv2 = testapp.get(f"/api/invoices/{inv['id']}", status=200).json
    assert inv2["notice_count"] == 1
    assert inv2["last_notice_name"] == "Erinnerung Nr. 1"

    # foreign notices: 404 for both verbs
    other = login(testapp, "bobby")
    testapp.put_json(
        f"/api/payment-notices/{first['id']}", {"name": "X"},
        headers=api_headers(other), status=404,
    )
    testapp.delete(
        f"/api/payment-notices/{first['id']}",
        headers=api_headers(other), status=404,
    )


def test_notice_deletion_order_and_remind_after_rewind(testapp, client_payload, db):
    """Only the most recent notice may be deleted (later letters freeze
    the history they reference); same-timestamp peers are all deletable.
    Deleting rewinds remind_after: to the previous notice's retreat, or -
    with none left - to the pristine anchor, as if never reminded."""
    from datetime import datetime, timedelta as td

    from ims.models import PaymentNotice

    token = login(testapp)
    client_id = _client(testapp, token, client_payload)
    inv = testapp.post_json(
        "/api/invoices", invoice_payload(client_id),
        headers=api_headers(token), status=201,
    ).json
    pristine = inv["remind_after"]  # = date_due at issue

    first = testapp.post_json(
        f"/api/invoices/{inv['id']}/notices", {"name": "Zahlungserinnerung"},
        headers=api_headers(token), status=201,
    ).json
    second = testapp.post_json(
        f"/api/invoices/{inv['id']}/notices", {"name": "1. Mahnung"},
        headers=api_headers(token), status=201,
    ).json

    # the EARLIER notice is protected while a later one exists
    res = testapp.delete(
        f"/api/payment-notices/{first['id']}",
        headers=api_headers(token), status=409,
    ).json
    assert "most recent" in res["error"]

    # deleting the latest rewinds to the previous notice's retreat
    # (its creation day + the snooze interval)
    testapp.delete(
        f"/api/payment-notices/{second['id']}",
        headers=api_headers(token), status=204,
    )
    after = testapp.get(f"/api/invoices/{inv['id']}", status=200).json
    first_day = date.fromisoformat(first["date_created"][:10])
    assert after["remind_after"] == (first_day + td(days=7)).isoformat()

    # deleting the last one resets to the pristine anchor
    testapp.delete(
        f"/api/payment-notices/{first['id']}",
        headers=api_headers(token), status=204,
    )
    after = testapp.get(f"/api/invoices/{inv['id']}", status=200).json
    assert after["remind_after"] == pristine

    # an explicit mute survives deletions (user decision, not bookkeeping)
    n = testapp.post_json(
        f"/api/invoices/{inv['id']}/notices", {"name": "Zahlungserinnerung"},
        headers=api_headers(token), status=201,
    ).json
    testapp.patch_json(f"/api/invoices/{inv['id']}", {"remind_after": None},
                       headers=api_headers(token), status=200)
    testapp.delete(f"/api/payment-notices/{n['id']}",
                   headers=api_headers(token), status=204)
    assert testapp.get(f"/api/invoices/{inv['id']}", status=200).json[
        "remind_after"] is None

    # same-timestamp peers: both deletable (deliberately not pedantic)
    a = testapp.post_json(
        f"/api/invoices/{inv['id']}/notices", {"name": "A"},
        headers=api_headers(token), status=201,
    ).json
    b = testapp.post_json(
        f"/api/invoices/{inv['id']}/notices", {"name": "B"},
        headers=api_headers(token), status=201,
    ).json

    def same_stamp(session):
        stamp = datetime(2026, 7, 1, 12, 0, 0)
        for nid in (a["id"], b["id"]):
            session.get(PaymentNotice, nid).date_created = stamp

    db(same_stamp)
    testapp.delete(f"/api/payment-notices/{a['id']}",
                   headers=api_headers(token), status=204)
    testapp.delete(f"/api/payment-notices/{b['id']}",
                   headers=api_headers(token), status=204)


def test_reminder_placeholders_advertised_completely():
    """REMINDER_PLACEHOLDERS (hint list via refdata) must equal the keys
    placeholder_values() substitutes - same pin as the invoice side."""
    from datetime import date as d
    from decimal import Decimal

    from babel import Locale

    from ims.models import Client, Invoice, User
    from ims.services.reminders import REMINDER_PLACEHOLDERS, placeholder_values

    user = User(username="u", password_hash="x", name="U", entity=0,
                currency="EUR", locale_invoices="de_DE")
    client = Client(name="C", entity=0)
    invoice = Invoice(number="26-00001", amount=Decimal("100.00"),
                      vat_perc=Decimal("19.00"),
                      date_service_start=d(2026, 6, 1),
                      date_service_end=d(2026, 6, 30))
    values = placeholder_values(user, client, invoice, None,
                                Locale.parse("de_DE"))
    assert set(values) == {f"::{n}::" for n in REMINDER_PLACEHOLDERS}
