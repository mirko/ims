import re
from base64 import b64decode
from datetime import date, timedelta

from .conftest import api_headers, invoice_payload, login


def _create_client(testapp, token, payload):
    return testapp.post_json(
        "/api/clients", payload, headers=api_headers(token), status=201
    ).json["id"]


def test_invoice_lifecycle(testapp, client_payload):
    token = login(testapp)
    client_id = _create_client(testapp, token, client_payload)

    # preview: renders, but persists nothing
    preview = testapp.post_json(
        "/api/invoices/preview",
        invoice_payload(client_id),
        headers=api_headers(token),
        status=200,
    ).json
    assert preview["final"]
    assert preview["output_mime"] == "text/plain"
    assert testapp.get("/api/invoices", status=200).json["invoices"] == []

    # issue
    created = testapp.post_json(
        "/api/invoices",
        invoice_payload(client_id),
        headers=api_headers(token),
        status=201,
    ).json
    year2 = date.today().strftime("%y")
    assert re.fullmatch(rf"{year2}-00001", created["number"])
    assert created["draft"] is False
    assert created["amount"] == "100.00"
    assert created["amount_gross"] == "119.00"
    assert created["vat_abs"] == "19.00"
    # placeholders were substituted at issue time
    assert created["salutation"] == "Dear ACME Corp,"
    assert created["signature"] == "Max Mustermann"
    invoice_id = created["id"]

    # listing envelope
    listing = testapp.get("/api/invoices", status=200).json
    assert listing["year"] == date.today().year
    assert listing["has_prev"] is False and listing["has_next"] is False
    assert [i["id"] for i in listing["invoices"]] == [invoice_id]
    assert "final" not in listing["invoices"][0]

    # user isolation
    login(testapp, "bobby")
    assert testapp.get("/api/invoices", status=200).json["invoices"] == []
    testapp.get(f"/api/invoices/{invoice_id}", status=404)

    # mark as paid / undo
    token = login(testapp)
    cleared = testapp.patch_json(
        f"/api/invoices/{invoice_id}",
        {"date_cleared": date.today().isoformat()},
        headers=api_headers(token),
        status=200,
    ).json
    assert cleared["date_cleared"] is not None
    uncleared = testapp.patch_json(
        f"/api/invoices/{invoice_id}",
        {"date_cleared": None},
        headers=api_headers(token),
        status=200,
    ).json
    assert uncleared["date_cleared"] is None

    # clients with invoices are protected against deletion
    testapp.delete(f"/api/clients/{client_id}", headers=api_headers(token), status=409)


def test_invoice_with_items_and_cancellation(testapp, client_payload):
    token = login(testapp)
    client_id = _create_client(testapp, token, client_payload)

    payload = invoice_payload(
        client_id,
        amount="0",
        vat_perc=None,
        items=[
            {"desc": "Consulting", "amount": "100.00", "vat_perc": "19.00"},
            {"desc": "Hosting", "amount": "50.00", "vat_perc": "7.00"},
            # explicit zero rate; rate-less items are only allowed under
            # the no-VAT treatments
            {"desc": "Donation", "amount": "10.00", "vat_perc": "0.00"},
        ],
    )
    created = testapp.post_json(
        "/api/invoices", payload, headers=api_headers(token), status=201
    ).json
    # net total is computed server-side from the items
    assert created["amount"] == "160.00"
    # 19 + 3.5 = multiple VAT rates as dict
    assert created["vat_abs"] == {"19.00": "19.00", "7.00": "3.50"}
    assert created["amount_gross"] == "182.50"
    assert [i["pos"] for i in created["items"]] == [1, 2, 3]

    # cancellation: negated amounts, next number, links both ways
    cancellation = testapp.post(
        f"/api/invoices/{created['id']}/cancel",
        headers=api_headers(token),
        status=200,
    ).json
    assert cancellation["amount"] == "-160.00"
    assert cancellation["cancels"]["id"] == created["id"]
    assert cancellation["number"] != created["number"]

    original = testapp.get(f"/api/invoices/{created['id']}", status=200).json
    assert original["cancelled"]["id"] == cancellation["id"]

    # neither cancelling twice nor cancelling a cancellation is allowed
    testapp.post(
        f"/api/invoices/{created['id']}/cancel", headers=api_headers(token), status=409
    )
    testapp.post(
        f"/api/invoices/{cancellation['id']}/cancel",
        headers=api_headers(token),
        status=409,
    )


def test_item_quantities(testapp, client_payload):
    """Quantities are optional but all-or-nothing; with them the item
    amount is the unit price and line totals derive per line (rounded
    per line, so the printed numbers recompute exactly)."""
    token = login(testapp)
    client_id = _create_client(testapp, token, client_payload)

    # mixed with/without -> rejected
    res = testapp.post_json(
        "/api/invoices",
        invoice_payload(client_id, amount="0", vat_perc=None, items=[
            {"desc": "A", "amount": "10.00", "vat_perc": "19.00", "quantity": "2"},
            {"desc": "B", "amount": "10.00", "vat_perc": "19.00"},
        ]),
        headers=api_headers(token), status=422,
    ).json
    assert "items" in res["errors"]

    # 23 x 2.00 = 46.00; 2.5 x 0.99 = 2.475 -> 2.48 per-line rounding
    created = testapp.post_json(
        "/api/invoices",
        invoice_payload(client_id, amount="0", vat_perc=None, items=[
            {"desc": "Widget", "amount": "2.00", "vat_perc": "19.00", "quantity": "23"},
            {"desc": "Stunden", "amount": "0.99", "vat_perc": "19.00", "quantity": "2.5"},
        ]),
        headers=api_headers(token), status=201,
    ).json
    assert created["amount"] == "48.48"  # 46.00 + 2.48
    # derived invoice-level flag for templates/consumers (never stored)
    assert created["with_quantities"] is True
    assert [i["quantity"] for i in created["items"]] == ["23.000", "2.500"]
    assert [i["line_total"] for i in created["items"]] == ["46.00", "2.48"]
    # the document shows the bare quantity and the LINE total
    # (locale-formatted; trailing zeros trimmed)
    text = b64decode(created["final"]).decode()
    assert "23 Widget" in text
    assert "46,00" in text
    assert "2,5 Stunden" in text

    # cancellation keeps quantities, negates unit prices and line totals
    cancellation = testapp.post(
        f"/api/invoices/{created['id']}/cancel", headers=api_headers(token), status=200
    ).json
    assert cancellation["amount"] == "-48.48"
    assert cancellation["with_quantities"] is True
    assert [i["quantity"] for i in cancellation["items"]] == ["23.000", "2.500"]
    assert [i["line_total"] for i in cancellation["items"]] == ["-46.00", "-2.48"]

    # drafts round-trip the quantity
    draft = testapp.post_json(
        "/api/invoices/drafts", {"items": [
            {"desc": "W", "amount": "2.00", "quantity": "3"},
        ]},
        headers=api_headers(token), status=201,
    ).json
    assert draft["items"][0]["quantity"] == "3.000"


def test_year_membership_criteria(testapp, client_payload, db):
    """The list's year is an OR of five membership criteria (default all):
    created/issued/service/paid in the year, plus invoices still open as
    of it - old receivables surface in the current view. Ordering stays
    by issue date."""
    from datetime import datetime

    from ims.models import Invoice

    token = login(testapp)
    client_id = _create_client(testapp, token, client_payload)
    year = date.today().year
    ids = {}
    for key in ("issued", "service", "paid", "unpaid"):
        ids[key] = testapp.post_json(
            "/api/invoices", invoice_payload(client_id),
            headers=api_headers(token), status=201,
        ).json["id"]

    def backdate(dbsession):
        last = datetime(year - 1, 6, 1)
        for key in ("service", "paid", "unpaid"):
            inv = dbsession.get(Invoice, ids[key])
            inv.date_created = last
            inv.date_issued = last
            inv.date_service_start = last.date()
            inv.date_service_end = last.date()
        # spans the year boundary into the current year
        dbsession.get(Invoice, ids["service"]).date_service_end = date(year, 2, 1)
        # cleared in the current year
        dbsession.get(Invoice, ids["paid"]).date_cleared = datetime(year, 1, 15)
        # "unpaid" stays uncleared - open as of the current year

    db(backdate)

    listing = testapp.get("/api/invoices", status=200).json
    got = {i["id"] for i in listing["invoices"]}
    assert got == set(ids.values())  # all four belong to the current year
    # ordering by issue date, newest first
    dates = [i["date_issued"] for i in listing["invoices"]]
    assert dates == sorted(dates, reverse=True)

    # a service period touching the year PARTIALLY belongs to BOTH
    # years it spans (Nov of last year - Feb of this year)
    for y in (year - 1, year):
        got = {i["id"] for i in testapp.get(
            f"/api/invoices?year={y}&match=service", status=200
        ).json["invoices"]}
        assert ids["service"] in got, f"span missing from {y}"
    # ... but not from years it never touches
    got = {i["id"] for i in testapp.get(
        f"/api/invoices?year={year - 2}&match=service", status=200
    ).json["invoices"]}
    assert ids["service"] not in got

    # single criteria isolate their slice
    for key in ("issued", "service", "paid"):
        got = {i["id"] for i in testapp.get(
            f"/api/invoices?match={key}", status=200
        ).json["invoices"]}
        # "issued" this year also matches the still-open backdated ones
        # under other criteria - here we assert per-criterion membership
        assert ids[key] in got, key
    unpaid = {i["id"] for i in testapp.get(
        "/api/invoices?match=unpaid", status=200
    ).json["invoices"]}
    assert ids["unpaid"] in unpaid and ids["paid"] not in unpaid

    # last year's page: the backdated ones belong there via "issued"
    got = {i["id"] for i in testapp.get(
        f"/api/invoices?year={year - 1}&match=issued", status=200
    ).json["invoices"]}
    assert got == {ids["service"], ids["paid"], ids["unpaid"]}

    testapp.get("/api/invoices?match=telepathy", status=400)


def test_businessyear_windows_and_taxation_basis(testapp, client_payload, db):
    """Year pages/exports follow the BUSINESS year (any anchor day) and,
    for exports, the user's taxation basis: Soll = issue date (§ 16
    UStG), Ist = payment date (§ 20 UStG). Switching the basis is frozen
    while the business year is active."""
    import io
    import zipfile
    from datetime import datetime

    from ims.models import Invoice, User

    token = login(testapp)
    client_id = _create_client(testapp, token, client_payload)
    year = date.today().year

    inv = testapp.post_json(
        "/api/invoices", invoice_payload(client_id),
        headers=api_headers(token), status=201,
    ).json

    # switching the taxation basis while the year is active -> frozen
    from .test_settings import _current_settings
    body = _current_settings(testapp)
    body["taxation_basis"] = "paid"
    res = testapp.put_json("/api/user", body, headers=api_headers(token), status=422).json
    assert "taxation_basis" in res["errors"]

    # give alice an April-anchored business year and a March invoice:
    # calendar year N, but business year N-1 (issued basis)
    def reshape(dbsession):
        user = dbsession.query(User).filter_by(username="alice").one()
        user.date_businessyear_start = date(year - 1, 4, 1)
        row = dbsession.get(Invoice, inv["id"])
        row.date_issued = datetime(year, 3, 15)      # in BY year-1
        row.date_cleared = datetime(year, 5, 2)      # in BY year

    db(reshape)

    # the March invoice belongs to business year N-1 via "issued"
    listing = testapp.get(f"/api/invoices?year={year - 1}&match=issued", status=200).json
    assert [i["id"] for i in listing["invoices"]] == [inv["id"]]
    assert listing["window_start"] == f"{year - 1}-04-01"
    assert listing["window_end"] == f"{year}-04-01"
    assert not testapp.get(
        f"/api/invoices?year={year}&match=issued", status=200
    ).json["invoices"]

    # Soll (default): the ZIP of business year N-1 contains it
    res = testapp.get(f"/api/invoices/archive?year={year - 1}", status=200)
    with zipfile.ZipFile(io.BytesIO(res.body)) as archive:
        assert archive.namelist() == [f"{inv['number']}.txt"]
    testapp.get(f"/api/invoices/archive?year={year}", status=404)

    # Ist: paid in May -> the invoice moves into business year N
    def flip_basis(dbsession):
        dbsession.query(User).filter_by(username="alice").one().taxation_basis = "paid"

    db(flip_basis)
    testapp.get(f"/api/invoices/archive?year={year - 1}", status=404)
    res = testapp.get(f"/api/invoices/archive?year={year}", status=200)
    with zipfile.ZipFile(io.BytesIO(res.body)) as archive:
        assert archive.namelist() == [f"{inv['number']}.txt"]

    # the revenue stats follow the business-year window too
    stats = testapp.get(f"/api/stats/monthly?year={year - 1}", status=200).json
    assert stats["year"] == year - 1
    assert stats["months"] == [4, 5, 6, 7, 8, 9, 10, 11, 12, 1, 2, 3]
    assert stats["issued"][11] == 100.0  # March = last window bucket


def test_year_archive_zip(testapp, client_payload):
    """The list view's bulk export: every issued document of one year in
    a ZIP, named by number; drafts excluded, foreign years/users 404."""
    import io
    import zipfile

    token = login(testapp)
    client_id = _create_client(testapp, token, client_payload)
    first = testapp.post_json(
        "/api/invoices", invoice_payload(client_id),
        headers=api_headers(token), status=201,
    ).json
    second = testapp.post_json(
        "/api/invoices", invoice_payload(client_id),
        headers=api_headers(token), status=201,
    ).json
    testapp.post_json(  # drafts never appear in the archive
        "/api/invoices/drafts", {"body": "stencil"},
        headers=api_headers(token), status=201,
    )

    res = testapp.get("/api/invoices/archive", status=200)
    assert res.content_type == "application/zip"
    year = date.today().year
    assert f"invoices-{year}.zip" in res.headers["Content-Disposition"]
    with zipfile.ZipFile(io.BytesIO(res.body)) as archive:
        names = sorted(archive.namelist())
        # the plain-text example template -> .txt files, named by number
        assert names == sorted(
            [f"{first['number']}.txt", f"{second['number']}.txt"]
        )
        content = archive.read(f"{first['number']}.txt")
        assert b64decode(first["final"]) == content

    # a year without invoices is a 404, not an empty archive
    testapp.get(f"/api/invoices/archive?year={year - 3}", status=404)
    testapp.get("/api/invoices/archive?year=nonsense", status=400)

    # user isolation: bobby has no invoices at all
    login(testapp, "bobby")
    testapp.get("/api/invoices/archive", status=404)


def test_year_printout_merged_pdf(testapp, client_payload, db):
    """The print counterpart of the ZIP: one merged inline PDF of the
    year's PDF documents; non-PDF (text-template) documents are not
    part of the print rendition; none printable -> 404."""
    import io

    import pikepdf

    from ims.models import Invoice

    token = login(testapp)
    client_id = _create_client(testapp, token, client_payload)
    first = testapp.post_json(
        "/api/invoices", invoice_payload(client_id),
        headers=api_headers(token), status=201,
    ).json
    second = testapp.post_json(
        "/api/invoices", invoice_payload(client_id),
        headers=api_headers(token), status=201,
    ).json

    # the text template's finals are not PDFs -> nothing printable yet
    testapp.get("/api/invoices/printout", status=404)

    def pdf_with_pages(n):
        doc = pikepdf.new()
        for _ in range(n):
            doc.add_blank_page(page_size=(595, 842))
        buf = io.BytesIO()
        doc.save(buf)
        return buf.getvalue()

    def swap_finals(dbsession):
        # stand in for PDF templates: hand the stored invoices real PDF
        # finals (2 and 3 pages) without needing a LaTeX/WeasyPrint run
        for invoice_id, pages in ((first["id"], 2), (second["id"], 3)):
            dbsession.get(Invoice, invoice_id).final = pdf_with_pages(pages)

    db(swap_finals)

    res = testapp.get("/api/invoices/printout", status=200)
    assert res.content_type == "application/pdf"
    assert "inline" in res.headers["Content-Disposition"]
    with pikepdf.open(io.BytesIO(res.body)) as merged:
        assert len(merged.pages) == 5  # 2 + 3, issue order

    testapp.get("/api/invoices/printout?year=nonsense", status=400)
    login(testapp, "bobby")
    testapp.get("/api/invoices/printout", status=404)


def test_only_last_invoice_deletable(testapp, client_payload):
    token = login(testapp)
    client_id = _create_client(testapp, token, client_payload)
    first = testapp.post_json(
        "/api/invoices", invoice_payload(client_id), headers=api_headers(token), status=201
    ).json
    second = testapp.post_json(
        "/api/invoices", invoice_payload(client_id), headers=api_headers(token), status=201
    ).json
    assert second["number"].endswith("00002")

    testapp.delete(f"/api/invoices/{first['id']}", headers=api_headers(token), status=409)
    testapp.delete(f"/api/invoices/{second['id']}", headers=api_headers(token), status=204)
    testapp.delete(f"/api/invoices/{first['id']}", headers=api_headers(token), status=204)


def test_invoice_validation(testapp, client_payload):
    token = login(testapp)
    client_id = _create_client(testapp, token, client_payload)

    res = testapp.post_json(
        "/api/invoices",
        invoice_payload(client_id, date_service_end="2000-01-01"),
        headers=api_headers(token),
        status=422,
    ).json
    assert "date_service_end" in res["errors"]

    res = testapp.post_json(
        "/api/invoices",
        invoice_payload(9999),
        headers=api_headers(token),
        status=422,
    ).json
    assert "client_id" in res["errors"]

    res = testapp.post_json(
        "/api/invoices",
        invoice_payload(client_id, template_id="nope"),
        headers=api_headers(token),
        status=422,
    ).json
    assert "template_id" in res["errors"]


def test_monthly_stats(testapp, client_payload):
    token = login(testapp)
    client_id = _create_client(testapp, token, client_payload)
    inv = testapp.post_json(
        "/api/invoices", invoice_payload(client_id), headers=api_headers(token), status=201
    ).json
    testapp.post_json(
        "/api/invoices", invoice_payload(client_id, amount="50.00"),
        headers=api_headers(token), status=201,
    )
    testapp.patch_json(
        f"/api/invoices/{inv['id']}",
        {"date_cleared": date.today().isoformat()},
        headers=api_headers(token),
        status=200,
    )

    stats = testapp.get("/api/stats/monthly", status=200).json
    assert sum(stats["issued"]) == 150.0
    assert sum(stats["cleared"]) == 100.0


def test_list_ordered_by_issue_date_newest_first(testapp, client_payload):
    """Issue date governs the list order (newest first, id as same-day
    tiebreak) - creation order is irrelevant, backdating must sort."""
    token = login(testapp)
    client_id = _create_client(testapp, token, client_payload)

    year = date.today().year
    def issue(day):
        return testapp.post_json(
            "/api/invoices",
            invoice_payload(client_id, date_issued=day,
                            date_service_start=day, date_service_end=day),
            headers=api_headers(token), status=201,
        ).json["id"]

    march = issue(f"{year}-03-10")
    january = issue(f"{year}-01-05")     # created second, backdated
    july_a = issue(f"{year}-07-01")
    july_b = issue(f"{year}-07-01")      # same day: id decides, newer first

    listing = testapp.get(f"/api/invoices?year={year}", status=200).json
    assert [i["id"] for i in listing["invoices"]] == [july_b, july_a, march, january]


def test_draft_lifecycle(testapp, client_payload):
    """Drafts: saved raw (placeholders intact, no number), freely editable
    and deletable, converted through the SAME issuing pipeline on issue
    (consume-on-issue: the row becomes the final invoice)."""
    token = login(testapp)

    # an EMPTY draft is legal - no client, no template, no amount
    draft = testapp.post_json(
        "/api/invoices/drafts", {"body": "Dear ::client_name::,"},
        headers=api_headers(token), status=201,
    ).json
    assert draft["draft"] is True
    assert draft["number"] is None
    assert draft["client_id"] is None
    assert draft["body"] == "Dear ::client_name::,"  # raw: a stencil

    # drafts live in their own collection, not the year view
    drafts = testapp.get("/api/invoices/drafts", status=200).json
    assert [d["id"] for d in drafts] == [draft["id"]]
    listing = testapp.get("/api/invoices", status=200).json
    assert "drafts" not in listing
    assert listing["invoices"] == []

    # issuing an incomplete draft names what is missing
    res = testapp.post_json(
        f"/api/invoices/{draft['id']}/issue", {}, headers=api_headers(token), status=422
    ).json
    assert "client_id" in res["errors"]

    # complete it via PUT
    client_id = testapp.post_json(
        "/api/clients", client_payload, headers=api_headers(token), status=201
    ).json["id"]
    payload = invoice_payload(client_id)
    payload["draft"] = True
    updated = testapp.put_json(
        f"/api/invoices/{draft['id']}", payload, headers=api_headers(token), status=200
    ).json
    assert updated["draft"] is True and updated["number"] is None

    # issue: number claimed, placeholders substituted, draft consumed
    issued = testapp.post_json(
        f"/api/invoices/{draft['id']}/issue", {"with_due_date": True},
        headers=api_headers(token), status=200,
    ).json
    assert issued["draft"] is False
    assert issued["number"] is not None
    assert "::client_name::" not in issued["salutation"]
    assert issued["final"]

    # the issued invoice left the drafts and lives in the year view; a
    # PUT now means edit-last, not draft editing (immutability of
    # non-last invoices: test_edit_last_invoice_reissues_under_same_number)
    assert testapp.get("/api/invoices/drafts", status=200).json == []
    listing = testapp.get("/api/invoices", status=200).json
    assert [i["id"] for i in listing["invoices"]] == [issued["id"]]


def test_draft_with_vat_rate_but_no_amount(testapp, client_payload):
    """What the form sends for an amount-less draft: a VAT rate (the form
    always has one under a with-VAT treatment) and no amount. Dumping it
    computed None x rate and answered 500."""
    token = login(testapp)
    draft = testapp.post_json(
        "/api/invoices/drafts", {"vat_perc": "19.00", "salutation": "Hallo"},
        headers=api_headers(token), status=201,
    ).json
    assert draft["amount"] is None and draft["vat_abs"] is None
    assert draft["amount_gross"] is None
    # and the drafts listing dumps it too
    testapp.get("/api/invoices/drafts", status=200)


def test_draft_issue_date_is_chosen_at_issue(testapp, client_payload):
    """A date stored on a draft row only records when the stencil was
    saved; issuing must not inherit it (that backdated the invoice). The
    issue request's date wins, else today - the date stays selectable."""
    token = login(testapp)
    client_id = testapp.post_json(
        "/api/clients", client_payload, headers=api_headers(token), status=201
    ).json["id"]
    year_start = date(date.today().year, 1, 1)
    stale = max(year_start, date.today() - timedelta(days=2)).isoformat()

    def make_draft():
        payload = invoice_payload(client_id, date_issued=stale)
        return testapp.post_json(
            "/api/invoices/drafts", payload, headers=api_headers(token), status=201
        ).json["id"]

    # no date in the request: today, not the stale stored one
    issued = testapp.post_json(
        f"/api/invoices/{make_draft()}/issue", {}, headers=api_headers(token), status=200
    ).json
    assert issued["date_issued"].startswith(date.today().isoformat())

    # an explicit date in the request is honoured (still selectable)
    issued = testapp.post_json(
        f"/api/invoices/{make_draft()}/issue", {"date_issued": date.today().isoformat()},
        headers=api_headers(token), status=200,
    ).json
    assert issued["date_issued"].startswith(date.today().isoformat())

    # and validated like everywhere else
    testapp.post_json(
        f"/api/invoices/{make_draft()}/issue", {"date_issued": "2026-09-31"},
        headers=api_headers(token), status=422,
    )


def test_draft_delete_is_free(testapp, client_payload):
    token = login(testapp)
    draft = testapp.post_json(
        "/api/invoices/drafts", {}, headers=api_headers(token), status=201
    ).json
    testapp.delete(f"/api/invoices/{draft['id']}", headers=api_headers(token), status=204)
    assert testapp.get("/api/invoices/drafts", status=200).json == []


def test_item_order_is_the_submitted_order(testapp, client_payload):
    """pos is server-assigned from the array order (schema: dump-only) -
    the frontend reorders by rearranging the array, nothing else."""
    token = login(testapp)
    client_id = _create_client(testapp, token, client_payload)
    payload = invoice_payload(client_id, items=[
        {"desc": "zweite", "amount": "20.00", "vat_perc": "19.00"},
        {"desc": "erste", "amount": "10.00", "vat_perc": "19.00"},
        {"desc": "dritte", "amount": "30.00", "vat_perc": "19.00"},
    ])
    created = testapp.post_json(
        "/api/invoices", payload, headers=api_headers(token), status=201
    ).json
    assert [(i["pos"], i["desc"]) for i in created["items"]] == [
        (1, "zweite"), (2, "erste"), (3, "dritte"),
    ]
    # the rendered document lists them in exactly that order
    text = b64decode(created["final"]).decode()
    assert text.index("zweite") < text.index("erste") < text.index("dritte")


def test_refund_rules(testapp, client_payload):
    """Same-day clearing must pass (midnight-vs-utcnow bug pinned), and a
    cancellation is refundable only from the day the original was paid."""
    token = login(testapp)
    client_id = _create_client(testapp, token, client_payload)
    today = date.today().isoformat()

    created = testapp.post_json(
        "/api/invoices", invoice_payload(client_id), headers=api_headers(token), status=201
    ).json
    cancellation = testapp.post(
        f"/api/invoices/{created['id']}/cancel", headers=api_headers(token), status=200
    ).json

    # original unpaid -> refund rejected with a FIELD error
    res = testapp.patch_json(
        f"/api/invoices/{cancellation['id']}", {"date_cleared": today},
        headers=api_headers(token), status=422,
    ).json
    assert "date_cleared" in res["errors"]
    assert created["number"] in res["errors"]["date_cleared"][0]

    # pay the original today -> refunding the SAME day is legal (the
    # cancellation's date_issued carries a clock time; day comparison)
    testapp.patch_json(
        f"/api/invoices/{created['id']}", {"date_cleared": today},
        headers=api_headers(token), status=200,
    )
    refunded = testapp.patch_json(
        f"/api/invoices/{cancellation['id']}", {"date_cleared": today},
        headers=api_headers(token), status=200,
    ).json
    assert refunded["date_cleared"].startswith(today)

    # but never BEFORE the original's payment day
    yesterday = (date.today() - timedelta(days=1)).isoformat()
    testapp.patch_json(
        f"/api/invoices/{cancellation['id']}", {"date_cleared": yesterday},
        headers=api_headers(token), status=422,
    )


def test_drafts_cannot_be_cleared(testapp, client_payload, db):
    """A draft is a stencil, not a receivable: marking it paid is refused
    by the API and, as a structural backstop, by a CHECK constraint."""
    from datetime import date

    import pytest
    from sqlalchemy.exc import IntegrityError

    token = login(testapp)
    res = testapp.post_json(
        "/api/invoices/drafts",
        {"date_cleared": date.today().isoformat()},
        headers=api_headers(token), status=422,
    ).json
    assert "date_cleared" in res["errors"]

    # the CHECK constraints back the freeze contract below the API
    from ims.models import Invoice

    def smuggle(session):
        session.add(Invoice(user_id=1, draft=True, number="SMUGGLED"))
        session.flush()

    with pytest.raises(IntegrityError):
        db(smuggle)


def test_issuing_resets_date_created(testapp, client_payload, db):
    """The issued invoice is a new document: consuming a draft must not
    carry the draft's creation time over."""
    from datetime import datetime

    from ims.models import Invoice

    token = login(testapp)
    client_id = testapp.post_json(
        "/api/clients", client_payload, headers=api_headers(token), status=201
    ).json["id"]
    draft = testapp.post_json(
        "/api/invoices/drafts", invoice_payload(client_id),
        headers=api_headers(token), status=201,
    ).json

    def backdate(session):
        session.get(Invoice, draft["id"]).date_created = datetime(2020, 1, 1)

    db(backdate)
    issued = testapp.post_json(
        f"/api/invoices/{draft['id']}/issue", {},
        headers=api_headers(token), status=200,
    ).json
    assert issued["date_created"].startswith(str(datetime.utcnow().year))


def test_internal_comment(testapp, client_payload):
    """The internal note is frontend-only: stored, listed (for the badge),
    editable on drafts - but never substituted, never rendered into the
    document, and never inherited by a cancellation."""
    token = login(testapp)
    client_id = _create_client(testapp, token, client_payload)

    # a bare draft may carry nothing but the note
    draft = testapp.post_json(
        "/api/invoices/drafts",
        {"comment": "internal draft note"},
        headers=api_headers(token),
        status=201,
    ).json
    assert draft["comment"] == "internal draft note"

    # issued: stored verbatim - placeholders stay raw (not document text)
    payload = invoice_payload(
        client_id, comment="internal only: discount agreed ::client_name::"
    )
    created = testapp.post_json(
        "/api/invoices", payload, headers=api_headers(token), status=201
    ).json
    assert created["comment"] == "internal only: discount agreed ::client_name::"
    document = b64decode(created["final"]).decode("utf-8")
    assert "internal only" not in document

    # the year listing exposes it (the list badge derives from presence)
    listing = testapp.get("/api/invoices", status=200).json
    listed = next(i for i in listing["invoices"] if i["id"] == created["id"])
    assert listed["comment"] == created["comment"]

    # a cancellation is a new document and does not inherit the note
    cancellation = testapp.post(
        f"/api/invoices/{created['id']}/cancel",
        headers=api_headers(token),
        status=200,
    ).json
    assert cancellation["comment"] is None


def test_prose_placeholders_advertised_completely():
    """PROSE_PLACEHOLDERS (what the hints advertise, via refdata) must
    equal the keys placeholder_values() actually substitutes - a
    placeholder cannot exist unadvertised, nor be advertised without
    existing (::service_period:: shipped hint-less once)."""
    from datetime import date as d

    from ims.models import Client, Invoice, User
    from ims.services.issuing import PROSE_PLACEHOLDERS, placeholder_values

    user = User(username="u", password_hash="x", name="U", entity=0,
                locale_invoices="de_DE")
    client = Client(name="C", entity=0)
    invoice = Invoice(date_service_start=d(2026, 6, 1),
                      date_service_end=d(2026, 6, 30))
    values = placeholder_values(invoice, user, client)
    assert set(values) == {f"::{n}::" for n in PROSE_PLACEHOLDERS}


def test_service_period_placeholder(testapp, client_payload):
    """::service_period:: substitutes the same convenience string the
    templates print for the service-period line (invoice locale, frozen
    at issue): whole calendar month -> named month."""
    token = login(testapp)
    client_id = _create_client(testapp, token, client_payload)

    created = testapp.post_json(
        "/api/invoices",
        invoice_payload(
            client_id,
            date_service_start="2026-06-01",
            date_service_end="2026-06-30",
            body="Leistungszeitraum: ::service_period::.",
        ),
        headers=api_headers(token),
        status=201,
    ).json
    # alice invoices in de_DE (conftest): full June prints as a name
    assert created["body"] == "Leistungszeitraum: Juni 2026."


def test_negative_quantity_is_a_discount_line(testapp, client_payload):
    """Negative quantities are legitimate deduction lines (-2 hours at the
    regular rate): the line total goes negative and reduces the invoice
    total. Zero is a free line: it shows the price and totals 0.00."""
    token = login(testapp)
    client_id = _create_client(testapp, token, client_payload)

    payload = invoice_payload(
        client_id,
        amount="0",
        vat_perc=None,
        items=[
            {"desc": "Consulting", "amount": "10.00", "vat_perc": "19.00",
             "quantity": "3"},
            {"desc": "Discount", "amount": "10.00", "vat_perc": "19.00",
             "quantity": "-2"},
        ],
    )
    created = testapp.post_json(
        "/api/invoices", payload, headers=api_headers(token), status=201
    ).json
    assert created["amount"] == "10.00"  # 3x10 - 2x10
    discount = next(i for i in created["items"] if i["desc"] == "Discount")
    assert discount["quantity"] == "-2.000"

    # zero is a FREE line: the price stays visible, the line totals 0.00
    payload["items"].append(
        {"desc": "Freebie", "amount": "5.00", "vat_perc": "19.00",
         "quantity": "0"}
    )
    created = testapp.post_json(
        "/api/invoices", payload, headers=api_headers(token), status=201
    ).json
    assert created["amount"] == "10.00"  # unchanged by the free line
    freebie = next(i for i in created["items"] if i["desc"] == "Freebie")
    assert freebie["quantity"] == "0.000"
    assert freebie["line_total"] == "0.00"


def test_internal_comment_editable_after_issue(testapp, client_payload):
    """The note never reaches the document, so it stays editable via PATCH
    on ANY issued invoice - not just the last one - and on cancellations;
    a comment-only PATCH must not disturb the payment state."""
    token = login(testapp)
    client_id = _create_client(testapp, token, client_payload)

    first = testapp.post_json(
        "/api/invoices", invoice_payload(client_id), headers=api_headers(token), status=201
    ).json
    testapp.post_json(
        "/api/invoices", invoice_payload(client_id), headers=api_headers(token), status=201
    )

    # `first` is no longer the last invoice - the note is editable anyway
    patched = testapp.patch_json(
        f"/api/invoices/{first['id']}",
        {"comment": "added long after issuing"},
        headers=api_headers(token),
        status=200,
    ).json
    assert patched["comment"] == "added long after issuing"

    # a comment-only PATCH leaves date_cleared alone
    cleared = testapp.patch_json(
        f"/api/invoices/{first['id']}",
        {"date_cleared": first["date_issued"][:10]},
        headers=api_headers(token),
        status=200,
    ).json
    assert cleared["date_cleared"] is not None
    still_cleared = testapp.patch_json(
        f"/api/invoices/{first['id']}",
        {"comment": None},
        headers=api_headers(token),
        status=200,
    ).json
    assert still_cleared["comment"] is None
    assert still_cleared["date_cleared"] == cleared["date_cleared"]

    # cancellations carry their own note, too
    cancellation = testapp.post(
        f"/api/invoices/{first['id']}/cancel", headers=api_headers(token), status=200
    ).json
    noted = testapp.patch_json(
        f"/api/invoices/{cancellation['id']}",
        {"comment": "customer threatened chargeback"},
        headers=api_headers(token),
        status=200,
    ).json
    assert noted["comment"] == "customer threatened chargeback"

    # everything else stays immutable through PATCH
    testapp.patch_json(
        f"/api/invoices/{first['id']}",
        {"amount": "1.00"},
        headers=api_headers(token),
        status=422,
    )


def test_edit_last_invoice_reissues_under_same_number(testapp, client_payload):
    """Edit-last mirrors delete-last: same eligibility (highest claimed
    position of the current business year), atomic release-and-reissue
    on the same row - number kept, counter intact, failures leave the
    original untouched."""
    token = login(testapp)
    client_id = _create_client(testapp, token, client_payload)
    first = testapp.post_json(
        "/api/invoices", invoice_payload(client_id),
        headers=api_headers(token), status=201).json
    last = testapp.post_json(
        "/api/invoices", invoice_payload(client_id, amount="50.00"),
        headers=api_headers(token), status=201).json

    # only the invoice holding the top position may be edited
    testapp.put_json(
        f"/api/invoices/{first['id']}", invoice_payload(client_id, amount="1.00"),
        headers=api_headers(token), status=409)

    # a failing edit (rate under a no-VAT treatment) rolls back completely
    bad = invoice_payload(client_id, amount="75.00",
                          vat_treatment="reverse_charge")
    testapp.put_json(
        f"/api/invoices/{last['id']}", bad, headers=api_headers(token), status=422)
    untouched = testapp.get(f"/api/invoices/{last['id']}", status=200).json
    assert untouched["number"] == last["number"]
    assert untouched["amount"] == "50.00"

    # the real edit: new amount, same number, same row, fresh document
    edited = testapp.put_json(
        f"/api/invoices/{last['id']}", invoice_payload(client_id, amount="75.00"),
        headers=api_headers(token), status=200).json
    assert edited["id"] == last["id"]
    assert edited["number"] == last["number"]
    assert edited["amount"] == "75.00"
    assert "75,00" in b64decode(edited["final"]).decode("utf-8")

    # the counter never moved: the next invoice continues the sequence
    third = testapp.post_json(
        "/api/invoices", invoice_payload(client_id, amount="10.00"),
        headers=api_headers(token), status=201).json
    assert third["number"] > edited["number"]

    # cancellations derive from their original and cannot be edited
    cancellation = testapp.post(
        f"/api/invoices/{third['id']}/cancel",
        headers=api_headers(token), status=200).json
    testapp.put_json(
        f"/api/invoices/{cancellation['id']}", invoice_payload(client_id),
        headers=api_headers(token), status=409)


def test_einvoice_groundwork_units_and_line_description(testapp, client_payload):
    """E-invoice data groundwork (EN 16931): per-item UN/ECE Rec 20 unit
    codes (BT-130, validated against the mirrored KoSIT list), the
    lump-sum line description for one-sum invoices (BT-153), both
    round-tripping; units survive onto cancellations; the code list is
    served via refdata."""
    token = login(testapp)
    client_id = _create_client(testapp, token, client_payload)

    units = testapp.get("/api/refdata", status=200).json["units"]
    codes = {u["id"] for u in units}
    assert len(units) > 1000 and {"HUR", "C62", "LS"} <= codes

    # per-item unit round-trips and is copied onto the cancellation
    created = testapp.post_json(
        "/api/invoices",
        invoice_payload(client_id, amount="0", vat_perc=None, items=[
            {"desc": "Beratung", "amount": "100.00", "quantity": "2",
             "unit": "HUR", "vat_perc": "19.00"},
        ]),
        headers=api_headers(token), status=201,
    ).json
    assert created["items"][0]["unit"] == "HUR"
    cancellation = testapp.post(
        f"/api/invoices/{created['id']}/cancel", headers=api_headers(token),
        status=200,
    ).json
    assert cancellation["items"][0]["unit"] == "HUR"

    # unknown codes are rejected against the mirrored list
    res = testapp.post_json(
        "/api/invoices",
        invoice_payload(client_id, amount="0", vat_perc=None, items=[
            {"desc": "X", "amount": "1.00", "unit": "NOPE", "vat_perc": "19.00"},
        ]),
        headers=api_headers(token), status=422,
    ).json
    assert "items" in res["errors"]

    # one-sum invoices carry the synthetic line's name; frozen like the rest
    solo = testapp.post_json(
        "/api/invoices",
        invoice_payload(client_id, amount_desc="Beratungsleistungen Juni 2026"),
        headers=api_headers(token), status=201,
    ).json
    assert solo["amount_desc"] == "Beratungsleistungen Juni 2026"
    # ...and never prints on its own - it reaches the paper document only
    # through the ::amount_desc:: placeholder (absent from this body)
    assert "Beratungsleistungen Juni" not in b64decode(solo["final"]).decode("utf-8")

    # ::amount_desc:: substitutes in prose at issue: one entry prints in
    # the body AND names the e-invoice line - by construction the printed
    # supply description and BT-153 cannot diverge (the shipped lump-sum
    # body default carries the token, see prose_default.body_lump_sum)
    solo = testapp.post_json(
        "/api/invoices",
        invoice_payload(
            client_id,
            amount_desc="Pauschale Softwarepflege Juli 2026",
            body="es wird folgende Leistung in Rechnung gestellt: ::amount_desc::",
        ),
        headers=api_headers(token), status=201,
    ).json
    assert solo["body"].endswith("Pauschale Softwarepflege Juli 2026")
    assert "Pauschale Softwarepflege Juli 2026" in b64decode(solo["final"]).decode("utf-8")

    # itemised invoices have no one-sum line: the token resolves to empty
    itemised = testapp.post_json(
        "/api/invoices",
        invoice_payload(client_id, amount="0", vat_perc=None,
                        body="Positionen: ::amount_desc::",
                        items=[{"desc": "Beratung", "amount": "100.00",
                                "vat_perc": "19.00"}]),
        headers=api_headers(token), status=201,
    ).json
    assert "::amount_desc::" not in itemised["body"]
    assert itemised["body"] == "Positionen: "
