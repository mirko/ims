"""Regenerate the README screenshots against seeded demo data.

Self-contained sibling of tests/test_browser.py (same headless-Chromium
setup, same waitress-on-an-ephemeral-port pattern), kept out of the test
suite on purpose: it renders LaTeX PDFs and takes a while. Run from the
repo root:

    .venv/bin/python docs/screenshots/generate.py

Requirements: chromium + chromedriver on PATH (see tests/test_browser.py
for the warm-profile workaround it reuses), the LaTeX toolchain from the
README (the g-brief2/scrlttr2 PDFs are part of the shots), and -
optionally - pillow for trimming trailing whitespace. The database is a
throwaway in a temp directory.

The seed covers every invoice state the UI can badge - paid, overdue
(with reminder history), snoozed, cancelled + refunded cancellation,
e-invoice and plain, internal note, drafts (one of them a protected
periodic template) - plus a verified VAT-ID check, so few screenshots
show many features. Dates are relative to today but clamped to the
current business year; run it mid-year for the fullest revenue chart.
"""

import shutil
import sys
import threading
import time
from datetime import date, timedelta
from pathlib import Path

import transaction
from webtest import TestApp

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from ims import main  # noqa: E402
from ims.models import (  # noqa: E402
    Base, Invoice, Periodic, User, get_engine, get_session_factory,
    get_tm_session,
)
from ims.security import hash_password  # noqa: E402

HERE = Path(__file__).resolve().parent
PASSWORD = "demo-password-123"
WIDTH = 1280

TODAY = date.today()
YEAR_START = date(TODAY.year, 1, 1)


def day(days_back: int) -> str:
    """today - days_back, clamped into the current business year."""
    result = TODAY - timedelta(days=days_back)
    return max(result, YEAR_START).isoformat()


# --------------------------------------------------------------- seeding

def build_app(tmp: Path):
    settings = {
        "sqlalchemy.url": f"sqlite:///{tmp}/demo.sqlite",
        "auth.secret": "screenshot-auth-secret",
        "session.secret": "screenshot-session-secret",
    }
    app = main({}, **settings)
    engine = get_engine(settings)
    Base.metadata.create_all(engine)
    session_factory = get_session_factory(engine)
    with transaction.manager:
        dbsession = get_tm_session(session_factory, transaction.manager)
        user = User(
            username="erika", password_hash=hash_password(PASSWORD),
            name="Musterfrau", name_first="Erika", entity=2,
            street="Beispielallee", house_nr="42", zip_code="10115",
            city="Berlin", country_id="DE",
            email="erika@musterfrau-it.example", www="musterfrau-it.example",
            phone="+49 30 1234567",
            tax_number="12/345/67890", vat_id="DE123456789",
            bank_name="Musterbank", iban="DE02120300000000202051",
            bic="BYLADEM1001",
            currency="EUR", vats_id="DE", invoice_nr_generator_id="e4a7e4c8",
            locale_interface="en", locale_invoices="en",
            date_businessyear_start=YEAR_START, defaults={},
        )
        dbsession.add(user)
    return app, settings, session_factory


def api(testapp, token):
    headers = {"X-CSRF-Token": token, "Accept": "application/json"}

    def post(path, body, status=201):
        return testapp.post_json(path, body, headers=headers, status=status).json

    def put(path, body, status=200):
        return testapp.put_json(path, body, headers=headers, status=status).json

    def patch(path, body, status=200):
        return testapp.patch_json(path, body, headers=headers, status=status).json

    return post, put, patch


def login_testapp(testapp):
    import re
    page = testapp.get("/login", status=200)
    token = re.search(r'name="csrf_token" value="([^"]+)"', page.text).group(1)
    testapp.post("/login", {"username": "erika", "password": PASSWORD,
                            "csrf_token": token}, status=302)
    page = testapp.get("/invoices", status=200)
    return re.search(r'name="csrf-token" content="([^"]+)"', page.text).group(1)


def invoice(client_id, template, issued_back, due_back=None, **extra):
    body = {
        "client_id": client_id,
        "template_id": template,
        "vat_treatment": "standard",
        "date_issued": day(issued_back),
        "date_service_start": day(issued_back + 12),
        "date_service_end": day(issued_back),
        "amount": "0",
        "vat_perc": "19.00",
        "items": [],
    }
    if due_back is not None:
        body["date_due"] = day(due_back)
    body.update(extra)
    return body


def seed(testapp, db):
    token = login_testapp(testapp)
    post, put, patch = api(testapp, token)

    # ---- catalogs: text presets (incl. reminder escalation), item presets
    post("/api/text-presets", {
        "name": "Standard letter", "language": "en", "reminder": False,
        "strings": {
            "salutation": ["Dear Sir or Madam,", "Dear Mr. ::client_name::,",
                           "Dear Ms. ::client_name::,"],
            "footer": "Thank you for your business!",
        },
    })
    post("/api/text-presets", {
        "name": "Payment reminder", "language": "en", "reminder": True,
        "strings": {"subject": "Payment reminder"},
    })
    post("/api/text-presets", {
        "name": "1st dunning notice", "language": "en", "reminder": True,
        "strings": {"subject": "1st dunning notice - payment overdue",
                    "body": ["our invoice ::invoice_number:: of "
                             "::invoice_date:: over ::amount_due:: remains "
                             "unpaid despite our reminder. Please settle "
                             "the amount immediately."]},
    })
    post("/api/item-presets", {
        "name": "Consulting hour", "language": "en", "desc": "Consulting",
        "amount": "95.00", "gross": False, "vat_perc": "19.00", "unit": "HUR",
        "quantities": True,
        "headers": {"quantity": "Hours", "desc": "Service", "amount": "Rate"},
    })
    post("/api/item-presets", {
        "name": "Support flat", "language": "en",
        "desc": "Monthly support flat rate", "amount": "240.00",
        "gross": False, "vat_perc": "19.00",
    })

    # ---- clients
    acme = post("/api/clients", {
        "name": "Acme GmbH", "entity": 0, "street": "Industriestr.",
        "house_nr": "5", "zip_code": "80331", "city": "München",
        "country_id": "DE", "email": "billing@acme.example",
        "buyer_reference": "04011000-1234512345-06",
    })["id"]
    alpen = post("/api/clients", {
        "name": "Alpen Software GmbH", "entity": 0, "street": "Bergweg",
        "house_nr": "12", "zip_code": "5020", "city": "Salzburg",
        "country_id": "AT", "vat_id": "ATU12345675",
        "email": "office@alpen-software.example",
        "buyer_reference": "AS-2026-011",
    })["id"]
    julia = post("/api/clients", {
        "name": "Beispiel", "name_first": "Julia", "entity": 2,
        "street": "Gartenstr.", "house_nr": "3", "zip_code": "50667",
        "city": "Köln", "country_id": "DE", "email": "julia@example.org",
        # e-invoice routing reference: for non-public clients any agreed
        # reference works (here: her customer number)
        "buyer_reference": "KD-2026-0007",
    })["id"]
    widget = post("/api/clients", {
        "name": "Widget Corp.", "entity": 0, "street": "Market St.",
        "house_nr": "500", "zip_code": "94105", "city": "San Francisco",
        "country_id": "US", "email": "ap@widget.example",
    })["id"]

    # verified VAT-ID check for the Austrian client (a plausible archived
    # eVatR answer: valid ID, all four fields matching)
    post(f"/api/clients/{alpen}/vat-check", {
        "id": "ev-2026-0715-001", "anfrageZeitpunkt": "2026-07-15T09:00:00",
        "status": "evatr-0000", "ergFirmenname": "A", "ergStrasse": "A",
        "ergPlz": "A", "ergOrt": "A",
    }, status=200)

    # ---- plain invoices (e-invoicing still off), oldest first;
    # paid across the past months so the dashboard chart has shape
    consulting_items = [
        {"desc": "Consulting", "amount": "95.00", "quantity": "8",
         "unit": "HUR", "vat_perc": "19.00"},
        {"desc": "Architecture workshop", "amount": "1200.00",
         "quantity": "1", "unit": "DAY", "vat_perc": "19.00"},
    ]
    headers = {"quantity": "Hours", "desc": "Service", "amount": "Rate"}

    i1 = post("/api/invoices", invoice(
        acme, "gbrief2", 175, due_back=161,
        items=consulting_items, item_headers=headers,
        body="please find our services for the period below invoiced "
             "as follows:",
    ))
    patch(f"/api/invoices/{i1['id']}", {"date_cleared": day(160)})

    i2 = post("/api/invoices", invoice(
        julia, "scrlttr2", 150, due_back=136, amount="380.00",
        amount_desc="Website maintenance, monthly flat rate",
        body="the following service is herewith being invoiced: "
             "::amount_desc::",
    ))
    patch(f"/api/invoices/{i2['id']}", {"date_cleared": day(130)})

    # paid, then cancelled: original + refunded cancellation
    i3 = post("/api/invoices", invoice(
        acme, "3460dc0e", 120, due_back=106, amount="950.00",
        amount_desc="On-site support day",
    ))
    patch(f"/api/invoices/{i3['id']}", {"date_cleared": day(100)})
    cancellation = testapp.post(
        f"/api/invoices/{i3['id']}/cancel",
        headers={"X-CSRF-Token": token, "Accept": "application/json"},
        status=200,
    ).json
    patch(f"/api/invoices/{cancellation['id']}", {"date_cleared": day(0)})

    i4 = post("/api/invoices", invoice(
        alpen, "gbrief2", 95, due_back=81, amount="2400.00", vat_perc=None,
        vat_treatment="reverse_charge",
        amount_desc="Backend development sprint",
        body="the following service is herewith being invoiced: "
             "::amount_desc::",
    ))
    patch(f"/api/invoices/{i4['id']}", {"date_cleared": day(78)})

    i5 = post("/api/invoices", invoice(
        widget, "3460dc0e", 60, due_back=46, amount="1800.00", vat_perc=None,
        vat_treatment="non_taxable_abroad",
        amount_desc="API integration consulting",
        comment="Conference discount agreed - one-off, do not repeat.",
    ))
    patch(f"/api/invoices/{i5['id']}", {"date_cleared": day(40)})

    # ---- switch e-invoicing ON for the recent invoices
    user = testapp.get("/api/user", status=200).json
    settings_body = {k: user[k] for k in (
        "username", "entity", "name", "name_first", "street", "house_nr",
        "zip_code", "city", "country_id", "email", "www", "phone", "mobile",
        "tax_number", "vat_id", "ku_id", "bank_name", "iban", "bic",
        "default_payment_days", "default_due_notice",
        "date_businessyear_start", "invoice_nr_generator_id", "currency",
        "vats_id", "locale_interface", "locale_invoices", "defaults",
    ) if k in user}
    settings_body["einvoice"] = True
    put("/api/user", settings_body)

    i6 = post("/api/invoices", invoice(
        acme, "gbrief2", 42, due_back=28,
        items=consulting_items, item_headers=headers,
        body="please find our services for the period below invoiced "
             "as follows:",
    ))
    patch(f"/api/invoices/{i6['id']}", {"date_cleared": day(25)})

    # THE showcase invoice: e-invoice, reverse charge, overdue, with a
    # reminder escalation trail (detail-view screenshot). gbrief2: the
    # only LaTeX template with reminder-letter support.
    i7 = post("/api/invoices", invoice(
        alpen, "gbrief2", 35, due_back=21, amount="3200.00", vat_perc=None,
        vat_treatment="reverse_charge",
        amount_desc="Backend development sprint, phase 2",
        body="the following service is herewith being invoiced: "
             "::amount_desc::",
    ))
    post(f"/api/invoices/{i7['id']}/notices", {"name": "Payment reminder"})
    post(f"/api/invoices/{i7['id']}/notices",
         {"name": "1st dunning notice",
          "body": "our invoice ::invoice_number:: of ::invoice_date:: over "
                  "::amount_due:: remains unpaid despite our reminder of "
                  "::reminder_count:: prior notice(s). Please settle the "
                  "amount immediately."})
    # a reminder was just issued, which snoozes the offer - reopen it so
    # the dashboard shows the overdue card
    patch(f"/api/invoices/{i7['id']}", {"remind_after": day(0)})

    # overdue but snoozed (badge)
    i9 = post("/api/invoices", invoice(
        julia, "scrlttr2", 14, due_back=7, amount="420.00",
        amount_desc="Website maintenance, monthly flat rate",
    ))
    patch(f"/api/invoices/{i9['id']}",
          {"remind_after": (TODAY + timedelta(days=7)).isoformat()})

    # open, not yet due
    post("/api/invoices", invoice(
        acme, "gbrief2", 8, due_back=-6,
        items=consulting_items, item_headers=headers,
        body="please find our services for the period below invoiced "
             "as follows:",
    ))

    # ---- drafts: one hand-written (with items, for the form shot) and
    # one owned by a periodic (protected, badge in the drafts row)
    draft = post("/api/invoices/drafts", {
        "client_id": alpen,
        "template_id": "gbrief2",
        "vat_treatment": "reverse_charge",
        "date_issued": day(0),
        "date_service_start": day(12),
        "date_service_end": day(0),
        "amount": "0",
        "vat_perc": None,
        "items": consulting_items,
        "item_headers": headers,
        "comment": "Waiting for the PO number before issuing.",
        "body": "please find our services for the period below invoiced "
                "as follows:",
    })

    def add_periodic(dbsession):
        from decimal import Decimal
        user_row = dbsession.query(User).filter_by(username="erika").one()
        template = Invoice(
            user_id=user_row.id, client_id=julia, template_id="scrlttr2",
            amount=Decimal("380.00"), vat_perc=Decimal("19.00"),
            vat_treatment="standard", draft=True,
            amount_desc="Website maintenance, monthly flat rate",
            body="the following service is herewith being invoiced: "
                 "::amount_desc::",
        )
        dbsession.add(template)
        dbsession.flush()
        dbsession.add(Periodic(
            user_id=user_row.id, name="Monthly maintenance",
            template_id=template.id, interval=1,
            date_first=TODAY - timedelta(days=63), times_issued=0,
            pre_post=False,
        ))

    db(add_periodic)
    return {"detail": i7["id"], "draft": draft["id"]}


# ------------------------------------------------------------ screenshots

def make_browser(tmp: Path):
    from selenium.webdriver import Chrome, ChromeOptions
    from selenium.webdriver.chrome.service import Service

    opts = ChromeOptions()
    # same warm-profile workaround as tests/test_browser.py (see its
    # docstring): Debian's chromium traps on a FRESH headless profile
    template = Path(__file__).resolve().parents[2] / "tests" / "chrome-profile-template"
    if template.is_dir():
        profile = tmp / "chrome-profile"
        shutil.copytree(template, profile)
        for junk in ("SingletonLock", "SingletonSocket", "SingletonCookie"):
            (profile / junk).unlink(missing_ok=True)
        opts.add_argument(f"--user-data-dir={profile}")
    chromium = shutil.which("chromium")
    if chromium:
        opts.binary_location = chromium
    for arg in ("--headless=new", "--no-sandbox", "--disable-dev-shm-usage",
                f"--window-size={WIDTH},1024", "--force-device-scale-factor=1",
                "--hide-scrollbars"):
        opts.add_argument(arg)
    return Chrome(service=Service(shutil.which("chromedriver")), options=opts)


PAGE_BOTTOM_JS = """
return Math.ceil(Math.max(
  document.documentElement.scrollHeight,
  ...[...document.querySelectorAll('body *')]
    .filter((el) => el.offsetParent !== null || el.tagName === 'CANVAS')
    .map((el) => el.getBoundingClientRect().bottom + window.scrollY)
));
"""


def set_viewport(driver, width, height):
    """set_window_size sets the OUTER window; even headless it carries
    ~177px of chrome, so the captured viewport comes out short. Measure
    the difference once and compensate."""
    driver.set_window_size(width, height)
    inner_w, inner_h = driver.execute_script(
        "return [window.innerWidth, window.innerHeight]")
    driver.set_window_size(width + (width - inner_w),
                           height + (height - inner_h))


def trim_bottom(path: Path, margin=24):
    """Crop trailing all-white rows (hidden elements can inflate the
    measured page height). Needs pillow; silently skipped without it."""
    try:
        from PIL import Image
    except ImportError:
        return
    img = Image.open(path)
    grey = img.convert("L")
    w, h = grey.size
    bottom = h
    while bottom > 1 and grey.crop((0, bottom - 1, w, bottom)).getextrema()[0] >= 250:
        bottom -= 1
    bottom = min(h, bottom + margin)
    if bottom < h:
        img.crop((0, 0, w, bottom)).save(path)


def full_page(driver, name, min_height=700, max_height=2600):
    """Resize the viewport to the page height and save the shot. The
    height is the bottom-most rendered element, measured twice because
    responsive content re-lays out after the first resize."""
    height = 0
    for _ in range(2):
        time.sleep(0.6)
        bottom = driver.execute_script(PAGE_BOTTOM_JS)
        height = min(max(bottom + 24, min_height), max_height)
        set_viewport(driver, WIDTH, height)
    time.sleep(0.4)
    driver.save_screenshot(str(HERE / name))
    trim_bottom(HERE / name)
    print(f"  {name} ({WIDTH}x{height})")


def wait_for(driver, condition, timeout=30):
    from selenium.webdriver.support.ui import WebDriverWait
    return WebDriverWait(driver, timeout).until(condition)


def shots(driver, base, ids):
    from selenium.webdriver.common.by import By

    def css(sel):
        return driver.find_elements(By.CSS_SELECTOR, sel)

    def ready(sel):
        return lambda d: [e for e in css(sel) if e.is_displayed()]

    # login
    driver.get(base + "/login")
    driver.find_element(By.NAME, "username").send_keys("erika")
    driver.find_element(By.NAME, "password").send_keys(PASSWORD)
    driver.find_element(By.CSS_SELECTOR, "button[type=submit]").click()
    wait_for(driver, lambda d: "/login" not in d.current_url)

    # 01: dashboard - overdue offer, due periodic, revenue chart
    driver.get(base + "/")
    wait_for(driver, ready(".card"))
    time.sleep(1.5)  # chart animation
    full_page(driver, "01-dashboard.png")

    # 02: invoice list - drafts block + one year of state badges
    driver.get(base + "/invoices")
    wait_for(driver, ready(".record-rows a"))
    full_page(driver, "02-invoices-list.png")

    # 03: invoice detail - e-invoice + overdue + reminder history, with
    # the Download dropdown OPEN
    driver.get(f"{base}/invoices/{ids['detail']}")
    wait_for(driver, ready(".invoice-facts"))
    time.sleep(2.5)  # embedded PDF
    for _ in range(2):
        bottom = driver.execute_script(PAGE_BOTTOM_JS)
        set_viewport(driver, WIDTH, min(max(bottom + 24, 700), 2600))
        time.sleep(0.6)
    driver.find_element(By.CSS_SELECTOR, ".dropdown-toggle-split").click()
    wait_for(driver, ready(".dropdown-menu.show"))
    time.sleep(0.3)
    driver.save_screenshot(str(HERE / "03-invoice-detail.png"))
    trim_bottom(HERE / "03-invoice-detail.png")
    print("  03-invoice-detail.png")

    # 04: the rendered dunning letter (overlay)
    driver.execute_script("document.body.click()")  # close the dropdown
    buttons = [b for b in css("button") if b.text == "View" and b.is_displayed()]
    driver.execute_script("arguments[0].click()", buttons[0])
    time.sleep(2.5)  # letter PDF loads into the overlay
    set_viewport(driver, WIDTH, 1400)
    time.sleep(0.5)
    driver.save_screenshot(str(HERE / "04-reminder-letter.png"))
    print("  04-reminder-letter.png")

    # 05: invoice form (draft): verified VAT-ID badge, cross-border
    # advisory, items with quantities/units, treatment select expanded
    driver.get(f"{base}/invoices/new?draft={ids['draft']}")
    wait_for(driver, ready("table.table"))
    wait_for(driver, ready(".badge.text-bg-success"))  # VAT-ID verified
    driver.execute_script(
        "const sel = document.querySelector('select[x-model=\"treatment\"]');"
        "sel.setAttribute('size', sel.options.length);")
    full_page(driver, "05-invoice-form.png")

    # 06: settings - business essentials, e-invoicing enabled
    driver.get(base + "/settings")
    wait_for(driver, ready("input"))
    full_page(driver, "06-settings.png")

    # 07: text presets with the editor open (gendered variants,
    # three-state fields, reminder subject) - a list ROW opens the editor
    driver.get(base + "/text-presets")
    rows = wait_for(driver, ready(".list-group-item"))
    driver.execute_script("arguments[0].click()", rows[0])
    wait_for(driver, ready("form input, form textarea"))
    time.sleep(0.6)
    full_page(driver, "07-text-presets.png")


def run():
    import tempfile

    with tempfile.TemporaryDirectory() as tmp:
        app, settings, session_factory = build_app(Path(tmp))
        testapp = TestApp(app)

        def db(fn):
            with transaction.manager:
                dbsession = get_tm_session(session_factory, transaction.manager)
                return fn(dbsession)

        print("seeding demo data (renders several PDFs - be patient) ...")
        ids = seed(testapp, db)

        from waitress.server import create_server
        server = create_server(app, host="127.0.0.1", port=0)
        threading.Thread(target=server.run, daemon=True).start()
        base = f"http://127.0.0.1:{server.effective_port}"

        driver = make_browser(Path(tmp))
        try:
            print("taking screenshots ...")
            shots(driver, base, ids)
        finally:
            driver.quit()
            server.close()
    print("done -", HERE)


if __name__ == "__main__":
    run()
