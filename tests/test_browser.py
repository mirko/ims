"""Real-browser smoke tests: the JS test harness the frontend was missing.

Supply-chain constraints (deliberate): the browser and driver are the
DISTRO packages (apt: chromium, chromium-driver - signature-verified by
apt); selenium from PyPI is only the pure-Python client. The chromedriver
path is passed explicitly so selenium-manager's unverified driver
auto-download from Google never triggers. Skipped entirely when the
distro binaries are absent.

The app under test runs in-process (waitress on an ephemeral port,
per-test temporary database); the WebTest fixtures seed data through the
same app instance the browser talks to.

Reference-host quirk: Debian's chromium 150 crashes with a silent
compiled-in CHECK trap (int3, near TemplateURLRef::HandleReplacement)
whenever a FRESH profile is initialized with first-run suppressed -
which headless mode and chromedriver both do. A once-initialized
profile bypasses the crash entirely. tests/chrome-profile-template/
holds such a warm profile (gitignored - machine-generated binary
state; ~2.6 MB): the tests copy it per session and run headless.
Recreate it after a chromium major upgrade or if it goes missing:
run `chromium --user-data-dir=tests/chrome-profile-template
about:blank` with a display, quit, delete Singleton* and cache dirs.
IMS_CHROME_PROFILE_TEMPLATE overrides the location. Without either,
the tests skip.
IMS_WEBDRIVER_URL=http://... connects to an external driver instead
of launching one.
"""

import os
import shutil
import threading

import pytest

from .conftest import PASSWORD, api_headers, invoice_payload, login

# alice's interface locale is de_DE (conftest) - the UI renders German;
# assertions therefore go through the catalog (wording-free convention)
from ims.l10n import ui_string


def U(key):
    return ui_string(key, "de")

CHROMIUM = shutil.which("chromium")
CHROMEDRIVER = shutil.which("chromedriver")
REMOTE_URL = os.environ.get("IMS_WEBDRIVER_URL")
# default to the checked-out (gitignored) template; see module docstring
_DEFAULT_TEMPLATE = os.path.join(os.path.dirname(__file__), "chrome-profile-template")
PROFILE_TEMPLATE = os.environ.get("IMS_CHROME_PROFILE_TEMPLATE") or (
    _DEFAULT_TEMPLATE if os.path.isdir(_DEFAULT_TEMPLATE) else None
)

pytestmark = pytest.mark.skipif(
    not REMOTE_URL and not (CHROMIUM and CHROMEDRIVER),
    reason="distro chromium/chromedriver not installed",
)

selenium = pytest.importorskip("selenium")

from selenium import webdriver  # noqa: E402
from selenium.common.exceptions import (  # noqa: E402
    SessionNotCreatedException,
    TimeoutException,
    WebDriverException,
)
from selenium.webdriver import Chrome, ChromeOptions  # noqa: E402
from selenium.webdriver.chrome.service import Service  # noqa: E402
from selenium.webdriver.common.by import By  # noqa: E402
from selenium.webdriver.support.ui import WebDriverWait  # noqa: E402


@pytest.fixture
def server(app):
    from waitress.server import create_server

    srv = create_server(app, host="127.0.0.1", port=0)
    threading.Thread(target=srv.run, daemon=True).start()
    yield f"http://127.0.0.1:{srv.effective_port}"
    srv.close()


@pytest.fixture(scope="session")
def profile_dir(tmp_path_factory):
    if not PROFILE_TEMPLATE:
        return None
    target = tmp_path_factory.mktemp("chrome-profile")
    shutil.copytree(PROFILE_TEMPLATE, target, dirs_exist_ok=True)
    for junk in ("SingletonLock", "SingletonSocket", "SingletonCookie"):
        (target / junk).unlink(missing_ok=True)
    return target


@pytest.fixture
def browser(profile_dir):
    opts = ChromeOptions()
    if profile_dir:
        opts.add_argument(f"--user-data-dir={profile_dir}")
    if CHROMIUM:
        opts.binary_location = CHROMIUM
    for arg in (
        "--headless=new",
        "--no-sandbox",
        "--disable-dev-shm-usage",
        "--window-size=1280,1024",
    ):
        opts.add_argument(arg)
    opts.set_capability("goog:loggingPrefs", {"browser": "ALL"})
    try:
        if REMOTE_URL:
            driver = webdriver.Remote(command_executor=REMOTE_URL, options=opts)
        else:
            driver = Chrome(service=Service(CHROMEDRIVER), options=opts)
    except (SessionNotCreatedException, WebDriverException) as exc:
        pytest.skip(f"browser failed to start ({exc.__class__.__name__}) - "
                    "sandboxed environment? see module docstring")
    driver.set_page_load_timeout(30)
    yield driver
    driver.quit()


def severe_console(driver):
    """SEVERE browser console entries (JS exceptions, failed requests)."""
    return [
        entry
        for entry in driver.get_log("browser")
        if entry["level"] == "SEVERE" and "favicon" not in entry["message"]
    ]


def visible_errors(driver):
    return [
        el.text
        for el in driver.find_elements(By.CSS_SELECTOR, ".alert-danger")
        if el.is_displayed() and el.text.strip()
    ]


def browser_login(driver, base_url):
    driver.get(base_url + "/login")
    driver.find_element(By.NAME, "username").send_keys("alice")
    driver.find_element(By.NAME, "password").send_keys(PASSWORD)
    driver.find_element(By.CSS_SELECTOR, "button[type=submit]").click()
    WebDriverWait(driver, 10).until(lambda d: "/login" not in d.current_url)


def test_login_and_dashboard(server, browser):
    browser_login(browser, server)
    browser.get(server + "/")
    WebDriverWait(browser, 10).until(
        lambda d: d.find_element(By.CSS_SELECTOR, "[x-data]")
    )
    assert visible_errors(browser) == []
    assert severe_console(browser) == []


def test_invoice_detail_renders_document(server, browser, testapp, client_payload):
    """Pins the invoice-detail regression: the document iframe lives inside
    <template x-if="inv"> and rendering it too early surfaced as a phantom
    "Network error" banner - only a real browser executes that path."""
    token = login(testapp)
    client_id = testapp.post_json(
        "/api/clients", client_payload, headers=api_headers(token), status=201
    ).json["id"]
    created = testapp.post_json(
        "/api/invoices",
        invoice_payload(client_id),
        headers=api_headers(token),
        status=201,
    ).json

    browser_login(browser, server)
    browser.get(f"{server}/invoices/{created['id']}")
    WebDriverWait(browser, 10).until(
        lambda d: d.find_element(
            By.CSS_SELECTOR, "iframe.document-frame"
        ).get_attribute("src").startswith("blob:")
    )
    assert visible_errors(browser) == []
    assert severe_console(browser) == []


def test_new_invoice_defaults_are_issuable(server, browser):
    """A fresh form under the default treatment (standard, with VAT) must
    default the VAT rate to the scheme's standard rate - it shipped with
    "none" preselected, which the server rightly rejects (422) but the
    form showed no highlighted field for (no error element under the
    select, fixed alongside)."""
    browser_login(browser, server)
    browser.get(server + "/invoices/new")
    WebDriverWait(browser, 10).until(
        lambda d: d.find_element(By.CSS_SELECTOR, "[x-data]")
    )
    # [x-data] is in the server HTML already; the select gets its value
    # only after Alpine loaded the settings - wait for that, not a read
    # racing it (intermittent "" failures in full-suite runs)
    read = lambda: browser.execute_script(
        "return document.querySelector('select[x-model=\"inv.vat_perc\"]').value"
    )
    try:
        WebDriverWait(browser, 10).until(lambda d: read() == "19")
    except TimeoutException:
        pass
    value = read()
    assert value == "19", f"VAT rate defaults to {value!r} instead of the standard rate"


def test_preset_select_shows_none_after_toggle_back(server, browser, testapp):
    """Alpine's .number modifier turns the empty option's "" into null;
    the select re-sync effect must coerce that back to "" - otherwise
    selectedIndex lands at -1 and the closed dropdown displays nothing."""
    from selenium.webdriver.support.ui import Select

    token = login(testapp)
    testapp.post_json(
        "/api/text-presets", {"name": "P1", "language": "de", "strings": {}},
        headers=api_headers(token), status=201,
    )
    browser_login(browser, server)
    browser.get(server + "/invoices/new")
    WebDriverWait(browser, 10).until(
        lambda d: d.find_element(By.CSS_SELECTOR, 'select[x-model\\.number="presetId"]')
    )
    sel = browser.find_element(By.CSS_SELECTOR, 'select[x-model\\.number="presetId"]')
    picker = Select(sel)
    WebDriverWait(browser, 10).until(lambda d: len(picker.options) >= 2)
    picker.select_by_index(1)
    picker.select_by_index(0)
    state = browser.execute_script(
        "return [arguments[0].selectedIndex, arguments[0].options[arguments[0].selectedIndex]?.text]",
        sel,
    )
    assert state[0] == 0, "closed dropdown shows nothing (selectedIndex -1)"
    assert U("invoice.preset_none") in state[1]


def test_item_reorder_buttons(server, browser):
    """Up/down controls rearrange the items array; server pos follows the
    array order, so the buttons are the whole reordering feature."""
    browser_login(browser, server)
    browser.get(server + "/invoices/new")
    WebDriverWait(browser, 10).until(
        lambda d: d.find_element(By.CSS_SELECTOR, "[x-data]")
    )
    add = browser.find_element(
        By.XPATH, f"//button[contains(., {U('invoice.add_item')!r})]")
    # layout shifts as rows appear; JS clicks avoid interception flakes
    browser.execute_script("arguments[0].click()", add)
    browser.execute_script("arguments[0].click()", add)
    rows = browser.find_elements(By.CSS_SELECTOR, "tbody tr")
    assert len(rows) == 2
    rows[0].find_element(By.CSS_SELECTOR, "input[x-model='item.desc']").send_keys("A")
    rows[1].find_element(By.CSS_SELECTOR, "input[x-model='item.desc']").send_keys("B")
    # move the second row up
    browser.execute_script(
        "arguments[0].click()",
        rows[1].find_element(By.CSS_SELECTOR, f"button[title='{U('invoice.move_up')}']"),
    )
    values = [
        r.find_element(By.CSS_SELECTOR, "input[x-model='item.desc']").get_attribute("value")
        for r in browser.find_elements(By.CSS_SELECTOR, "tbody tr")
    ]
    assert values == ["B", "A"]
    # boundary buttons disabled
    rows = browser.find_elements(By.CSS_SELECTOR, "tbody tr")
    assert rows[0].find_element(By.CSS_SELECTOR, f"button[title='{U('invoice.move_up')}']").get_attribute("disabled")
    assert rows[1].find_element(By.CSS_SELECTOR, f"button[title='{U('invoice.move_down')}']").get_attribute("disabled")


def test_prefill_conflict_dialog(server, browser, testapp):
    """A setting change that would prefill a DIFFERENT default into a
    hand-edited field raises the choice dialog; an auto-filled field
    still swaps silently (no false conflict)."""
    browser_login(browser, server)
    browser.get(server + "/invoices/new")
    WebDriverWait(browser, 10).until(lambda d: d.find_element(By.ID, "due_enabled"))
    WebDriverWait(browser, 10).until(
        lambda d: d.find_element(By.CSS_SELECTOR, 'input[x-model="inv.payment_terms"]').get_attribute("value")
    )
    pt = browser.find_element(By.CSS_SELECTOR, 'input[x-model="inv.payment_terms"]')
    shown = lambda: browser.execute_script(
        "return document.getElementById('modal_prefill').classList.contains('show')"
    )
    toggle = lambda: browser.execute_script(
        "arguments[0].click()", browser.find_element(By.ID, "due_enabled")
    )

    # auto-filled field: toggle swaps silently
    before = pt.get_attribute("value")
    toggle()
    WebDriverWait(browser, 5).until(lambda d: pt.get_attribute("value") != before)
    assert not shown()
    toggle()

    # hand-edited field: toggle raises the dialog, field left intact
    pt.clear()
    pt.send_keys("Custom terms.")
    # let Alpine flush the typed value into its model before the watcher
    # reads it (else the toggle sees the old auto-filled value)
    WebDriverWait(browser, 5).until(
        lambda d: d.execute_script(
            "return Alpine.$data(arguments[0]).inv.payment_terms", pt
        ) == "Custom terms."
    )
    toggle()
    WebDriverWait(browser, 5).until(lambda d: shown())
    assert pt.get_attribute("value") == "Custom terms."

    settled = lambda: browser.execute_script(
        "return !document.getElementById('modal_prefill').classList.contains('show')"
        " && !document.querySelector('.modal-backdrop')"
    )

    # keep my edits
    browser.execute_script("document.querySelector('#modal_prefill .btn-secondary').click()")
    WebDriverWait(browser, 5).until(lambda d: settled())
    assert pt.get_attribute("value") == "Custom terms."

    # replace with defaults
    toggle()
    WebDriverWait(browser, 5).until(lambda d: shown())
    browser.execute_script("document.querySelector('#modal_prefill .btn-primary').click()")
    WebDriverWait(browser, 5).until(lambda d: not shown())
    assert pt.get_attribute("value") != "Custom terms."


def test_placeholder_hint_lists_every_placeholder(server, browser, testapp):
    """The form hint is BUILT from refdata's placeholder list (which a
    server test pins against the substitution code), so every
    placeholder appears - ::service_period:: shipped without a hint
    mention once. Also carries the shared formatting sentence."""
    from ims.services.issuing import PROSE_PLACEHOLDERS

    browser_login(browser, server)
    browser.get(server + "/invoices/new")
    WebDriverWait(browser, 10).until(
        lambda d: d.execute_script(
            "const el = document.querySelector('small[x-text=\"phHint()\"]');"
            "return el && el.textContent.trim()"
        )
    )
    hint = browser.execute_script(
        "return document.querySelector('small[x-text=\"phHint()\"]').textContent"
    )
    for name in PROSE_PLACEHOLDERS:
        assert f"::{name}::" in hint, f"hint misses ::{name}::"
    assert "**" in hint  # the formatting sentence rides along
    assert severe_console(browser) == []


def test_smtp_encryption_suggests_port(server, browser):
    """The encryption picker pre-fills the conventional port, but never
    overrides a port the user has typed (STARTTLS -> 587, SSL/TLS -> 465,
    none -> 25; a hand-set port sticks - 25 is a valid STARTTLS port)."""
    from selenium.webdriver.support.ui import Select

    browser_login(browser, server)
    browser.get(server + "/settings")
    WebDriverWait(browser, 10).until(
        lambda d: d.find_element(By.CSS_SELECTOR, 'select[x-model="form.smtp_encryption"]')
    )
    enc = Select(browser.find_element(By.CSS_SELECTOR, 'select[x-model="form.smtp_encryption"]'))
    port = browser.find_element(By.CSS_SELECTOR, 'input[x-model="form.smtp_port"]')

    enc.select_by_value("starttls")
    WebDriverWait(browser, 5).until(lambda d: port.get_attribute("value") == "587")
    enc.select_by_value("ssltls")
    WebDriverWait(browser, 5).until(lambda d: port.get_attribute("value") == "465")

    # hand-edit the port -> a later encryption change must not clobber it
    port.clear()
    port.send_keys("2525")
    WebDriverWait(browser, 5).until(
        lambda d: d.execute_script(
            "return Alpine.$data(arguments[0]).form.smtp_port", port
        ) in ("2525", 2525)
    )
    enc.select_by_value("starttls")
    assert port.get_attribute("value") == "2525", "custom port was overwritten"
    assert severe_console(browser) == []


def test_send_email_dialog_prefill(server, browser, testapp):
    """The send-by-e-mail dialog pre-fills the recipient (client address)
    and the localized subject/body with the invoice number; "To me"
    retargets it to the user's own address."""
    from .test_settings import _current_settings

    token = login(testapp)
    body = _current_settings(testapp)
    body.update(smtp_host="smtp.example.org", smtp_port=587,
                smtp_encryption="starttls", smtp_username="u", smtp_password="p")
    testapp.put_json("/api/user", body, headers=api_headers(token), status=200)

    client_id = testapp.post_json(
        "/api/clients",
        {"entity": 0, "name": "ACME", "street": "S", "house_nr": "1",
         "zip_code": "1", "city": "H", "country_id": "DE", "email": "billing@acme.de"},
        headers=api_headers(token), status=201).json["id"]
    inv = testapp.post_json("/api/invoices", invoice_payload(client_id),
                            headers=api_headers(token), status=201).json

    browser_login(browser, server)
    browser.get(f"{server}/invoices/{inv['id']}")
    send = WebDriverWait(browser, 10).until(
        lambda d: d.find_element(
            By.XPATH, f"//button[contains(., {U('detail.send_email')!r})]")
    )
    browser.execute_script("arguments[0].click()", send)
    WebDriverWait(browser, 5).until(
        lambda d: d.find_element(By.ID, "modal_email").get_attribute("class").find("show") >= 0
    )
    to = browser.find_element(By.CSS_SELECTOR, '#modal_email input[x-model="email.to"]')
    WebDriverWait(browser, 5).until(lambda d: to.get_attribute("value") == "billing@acme.de")
    subject = browser.find_element(By.CSS_SELECTOR, '#modal_email input[x-model="email.subject"]')
    assert inv["number"] in subject.get_attribute("value")

    # "To me" retargets to the user's own address
    browser.execute_script(
        "arguments[0].click()",
        browser.find_element(By.XPATH, f"//button[contains(., {U('email.to_me')!r})]"))
    WebDriverWait(browser, 5).until(lambda d: to.get_attribute("value") == "max@example.org")
    assert severe_console(browser) == []


def test_zero_quantity_stays_zero(server, browser, testapp):
    """A typed quantity must stand as typed: qtyOf() shipped as
    `parseAmount(qty) || 1`, silently rewriting an explicit 0 into
    quantity 1 on the issued document. 0 is a valid FREE line now
    (price visible, line total 0.00), negative a deduction line - and
    only a BLANKED field keeps the mid-edit "counts as 1" convenience."""
    browser_login(browser, server)
    browser.get(server + "/invoices/new")
    WebDriverWait(browser, 10).until(
        lambda d: d.find_element(By.CSS_SELECTOR, "[x-data]")
    )
    add = browser.find_element(
        By.XPATH, f"//button[contains(., {U('invoice.add_item')!r})]")
    browser.execute_script("arguments[0].click()", add)
    browser.execute_script(
        "arguments[0].click()",
        browser.find_element(By.CSS_SELECTOR, 'input[\\:checked="quantitiesEnabled"]'),
    )
    row = browser.find_element(By.CSS_SELECTOR, "tbody tr")
    row.find_element(By.CSS_SELECTOR, "input[x-model='item.desc']").send_keys("Consulting")
    row.find_element(By.CSS_SELECTOR, "input[x-model='item.amount']").send_keys("100")
    qty = row.find_element(By.CSS_SELECTOR, "input[x-model='item.quantity']")
    qty.clear()
    qty.send_keys("0")
    WebDriverWait(browser, 5).until(
        lambda d: d.execute_script(
            "return Alpine.$data(arguments[0]).inv.items[0].quantity", qty
        ) == "0"
    )
    state = browser.execute_script(
        "const c = Alpine.$data(arguments[0]);"
        "return [c.qtyOf(c.inv.items[0]), c.lineNet(c.inv.items[0])]", qty)
    assert state == [0, 0], f"typed 0 must stay 0 (got qty={state[0]}, line={state[1]})"

    # negative: a deduction line, honestly negative in the live total
    browser.execute_script(
        "arguments[0].value = '-2';"
        "arguments[0].dispatchEvent(new Event('input', {bubbles: true}))", qty)
    state = browser.execute_script(
        "const c = Alpine.$data(arguments[0]);"
        "return [c.qtyOf(c.inv.items[0]), c.lineNet(c.inv.items[0])]", qty)
    assert state == [-2, -200]

    # a BLANKED field keeps the mid-edit "counts as 1" convenience
    # (clear() alone fires no input event, which x-model listens on)
    browser.execute_script(
        "arguments[0].value = '';"
        "arguments[0].dispatchEvent(new Event('input', {bubbles: true}))", qty)
    WebDriverWait(browser, 5).until(
        lambda d: d.execute_script(
            "return Alpine.$data(arguments[0]).qtyOf(Alpine.$data(arguments[0]).inv.items[0])", qty
        ) == 1
    )
    assert severe_console(browser) == []


def test_switching_invoice_template_does_not_warn_about_prose(server, browser, testapp):
    """The invoice template does not feed the prose prefill chain, so
    switching it must not recompute prose - it shipped with an
    inv.template_id watcher that did, raising "replace edited fields?"
    for any hand-edited prose whenever the template changed."""
    browser_login(browser, server)
    browser.get(server + "/invoices/new")
    WebDriverWait(browser, 10).until(
        lambda d: d.find_element(By.CSS_SELECTOR, 'textarea[x-model="inv.footer"]').get_attribute("value")
    )
    footer = browser.find_element(By.CSS_SELECTOR, 'textarea[x-model="inv.footer"]')
    footer.clear()
    footer.send_keys("Handwritten footer")
    WebDriverWait(browser, 5).until(
        lambda d: d.execute_script(
            "return Alpine.$data(arguments[0]).inv.footer", footer
        ) == "Handwritten footer"
    )

    # change the template through the same reactive path the <select>
    # drives (the watcher under test fires on inv.template_id)
    changed = browser.execute_script(
        "const c = Alpine.$data(arguments[0]);"
        "const other = c.templatesForTreatment.find(t => t.id !== c.inv.template_id);"
        "if (!other) return false;"
        "c.inv.template_id = other.id; return true;",
        footer,
    )
    if not changed:
        pytest.skip("only one invoice template registered - no switch to test")

    shown, pending = browser.execute_script(
        "return [document.getElementById('modal_prefill').classList.contains('show'),"
        " Alpine.$data(arguments[0]).pendingPrefill]", footer
    )
    assert not shown and not pending, (
        f"switching the invoice template raised the prefill dialog ({pending!r})"
    )
    assert footer.get_attribute("value") == "Handwritten footer"
    assert severe_console(browser) == []


def _new_invoice_form(browser, server, wait_for='textarea[x-model="inv.footer"]'):
    browser_login(browser, server)
    browser.get(server + "/invoices/new")
    WebDriverWait(browser, 10).until(
        lambda d: d.find_element(By.CSS_SELECTOR, wait_for).get_attribute("value")
    )
    el = browser.find_element(By.CSS_SELECTOR, wait_for)
    data = lambda js: browser.execute_script(
        "const c = Alpine.$data(arguments[0]);" + js, el)
    return el, data


def test_impossible_date_is_refused_not_dropped(server, browser, testapp):
    """A native date input holding "31.09.2026" reports value "" plus
    validity.badInput; the form dropped the field (draft) instead of
    saying so. Now every save/preview/issue path refuses with an inline
    error. badInput is stubbed per element - typing into a date input is
    locale-dependent in headless Chromium."""
    el, data = _new_invoice_form(browser, server)
    browser.execute_script(
        "const i = document.querySelector('input[x-model=\"inv.date_service_end\"]');"
        "Object.defineProperty(i, 'validity', {value: {badInput: true}});")
    url = browser.current_url
    data("c.saveDraft();")
    errors = data("return c.errors;")
    assert errors.get("date_service_end") == [U("error.invalid_date")]
    assert browser.current_url == url  # nothing saved, no redirect
    assert U("error.invalid_date") in browser.find_element(
        By.XPATH, "//input[@x-model='inv.date_service_end']/following-sibling::div").text
    assert severe_console(browser) == []


def test_emptied_item_table_drops_preset_captions(server, browser, testapp):
    """Captions a preset row brought must not survive the table emptying:
    a later free-text row inherited them (e.g. "Länge / m")."""
    el, data = _new_invoice_form(browser, server)
    data("c.itemHeaders = {quantity: 'Länge / m', desc: 'Material'}; c.addItem();")
    WebDriverWait(browser, 5).until(lambda d: data("return c.inv.items.length;") == 1)
    data("c.removeItem(0);")
    WebDriverWait(browser, 5).until(
        lambda d: data("return c.itemHeaders;") == {"quantity": "", "desc": ""})
    data("c.addItem();")
    assert data("return c.itemHeaders;") == {"quantity": "", "desc": ""}
    assert severe_console(browser) == []


def test_unchanged_default_never_asks_to_replace(server, browser, testapp):
    """The "replace edited fields?" question compared the edited text with
    the NEW default, so any trigger flagged every edited field even when
    its default did not change - e.g. switching between two company
    clients, or re-asking right after the user chose to keep their text."""
    token = login(testapp)
    ids = [testapp.post_json(
        "/api/clients",
        {"entity": 0, "name": n, "street": "S", "house_nr": "1", "zip_code": "1",
         "city": "H", "country_id": "DE"},
        headers=api_headers(token), status=201).json["id"] for n in ("A GmbH", "B GmbH")]
    el, data = _new_invoice_form(browser, server)
    el.clear()
    el.send_keys("Handwritten footer")
    WebDriverWait(browser, 5).until(
        lambda d: data("return c.inv.footer;") == "Handwritten footer")
    for cid in ids:  # same entity -> same defaults -> no question
        data(f"c.inv.client_id = {cid};")
        WebDriverWait(browser, 5).until(
            lambda d: data("return String(c.inv.client_id);") == str(cid))
        assert not data("return c.pendingPrefill;")
        assert not browser.execute_script(
            "return document.getElementById('modal_prefill').classList.contains('show')")
    assert data("return c.inv.footer;") == "Handwritten footer"
    assert severe_console(browser) == []


def test_unsaved_changes_guard(server, browser, testapp):
    """Leaving the form with unsaved input asks first; an untouched form
    and the form's own post-save navigation do not."""
    el, data = _new_invoice_form(browser, server)
    WebDriverWait(browser, 5).until(lambda d: data("return c._baseline !== null;"))
    unload = ("const e = new Event('beforeunload', {cancelable: true});"
              "window.dispatchEvent(e); return e.defaultPrevented;")
    assert data("return c.dirty;") is False
    assert browser.execute_script(unload) is False
    el.clear()
    el.send_keys("Typed something")
    WebDriverWait(browser, 5).until(lambda d: data("return c.dirty;") is True)
    assert browser.execute_script(unload) is True
    data("c._leaving = true;")  # what _leave() sets before navigating
    assert browser.execute_script(unload) is False


def test_placeholder_gaps_are_flagged(server, browser, testapp):
    """Prose using a placeholder this invoice has no value for printed a
    gap ("bis zum ."): ::date_due:: with the due date switched off,
    ::amount_desc:: on an itemised invoice. The form now names the
    placeholder and the fields using it - advisory, nothing blocked."""
    el, data = _new_invoice_form(browser, server)
    data("c.amountDescEnabled = true; c.inv.amount_desc = 'Beratung';")
    WebDriverWait(browser, 5).until(lambda d: data("return c.placeholderGaps;") == [])
    gaps = browser.find_element(By.CSS_SELECTOR, ".placeholder-gaps")
    # the DOM follows the computed list in a later Alpine effect: wait
    # for it instead of asserting it in the same instant
    WebDriverWait(browser, 5).until(lambda d: not gaps.is_displayed())

    # due date off: the DEFAULT terms switch to the no-due wording (no
    # gap); hand-written terms using ::date_due:: are flagged
    data("c.dueEnabled = false;")
    WebDriverWait(browser, 5).until(lambda d: data("return c.inv.payment_terms;")
                                    and "::date_due::" not in data("return c.inv.payment_terms;"))
    assert data("return c.placeholderGaps;") == []
    data("c.inv.payment_terms = 'Zahlbar bis ::date_due::';")
    due_gap = U("placeholder.empty_date_due").replace("{fields}", U("prose.payment_terms"))
    WebDriverWait(browser, 5).until(lambda d: data("return c.placeholderGaps;") == [due_gap])
    WebDriverWait(browser, 5).until(
        lambda d: gaps.is_displayed() and due_gap in gaps.text)

    # items: the one-sum line name has no value any more
    data("c.inv.footer = 'Betrifft: ::amount_desc::'; c.addItem();")
    desc_gap = U("placeholder.empty_amount_desc").replace("{fields}", U("prose.footer"))
    WebDriverWait(browser, 5).until(
        lambda d: data("return c.placeholderGaps;") == [due_gap, desc_gap])

    # e-invoice references: empty without e-invoicing
    data("c.inv.valediction = 'Ref ::buyer_reference::';")
    ref_gap = U("placeholder.empty_buyer_reference").replace("{fields}", U("prose.valediction"))
    WebDriverWait(browser, 5).until(
        lambda d: data("return c.placeholderGaps;") == [due_gap, desc_gap, ref_gap])
    assert severe_console(browser) == []


def test_einvoice_reference_fields(server, browser, testapp, client_payload):
    """Buyer reference and order number - and the EN 16931 codes in the
    tooltips of the e-invoice-relevant fields - appear only while
    e-invoicing is on. The buyer reference starts as the client's default (sent as null
    = inherit), can be overridden, and is replaced WITHOUT asking on a
    client switch."""
    from .test_einvoice import enable_einvoice

    token = login(testapp)
    ids = [testapp.post_json(
        "/api/clients", dict(client_payload, name=name, email="x@example.org",
                             buyer_reference=ref),
        headers=api_headers(token), status=201).json["id"]
        for name, ref in (("A GmbH", "REF-A"), ("B GmbH", "REF-B"))]
    sel = 'input[x-model="inv.buyer_reference"]'

    el, data = _new_invoice_form(browser, server)
    assert not browser.find_elements(By.CSS_SELECTOR, sel)
    codes = lambda: browser.execute_script(
        "return [...document.querySelectorAll('[title]')].map(e => e.title)"
        ".filter(t => t.includes('EN 16931')).map(t => t.split(': ').pop());")
    assert codes() == []
    due_title = lambda: browser.find_element(
        By.CSS_SELECTOR, 'label[for="due_enabled"]').get_attribute("title")
    assert "EN 16931" not in due_title()

    enable_einvoice(testapp, token)
    browser.get(server + "/invoices/new")  # already logged in
    WebDriverWait(browser, 10).until(lambda d: d.find_elements(By.CSS_SELECTOR, sel))
    el = browser.find_element(By.CSS_SELECTOR, sel)
    data = lambda js: browser.execute_script(
        "const c = Alpine.$data(arguments[0]);" + js, el)
    WebDriverWait(browser, 10).until(lambda d: data("return c.loading === false;"))
    data(f"c.inv.client_id = {ids[0]};")
    WebDriverWait(browser, 5).until(lambda d: data("return c.inv.buyer_reference;") == "REF-A")
    assert browser.find_element(By.CSS_SELECTOR, sel).get_attribute("value") == "REF-A"
    assert data("return c.payload().buyer_reference;") is None  # inherit

    data("c.inv.buyer_reference = 'OVERRIDE'; c.inv.order_reference = 'PO-1';")
    assert data("return [c.payload().buyer_reference, c.payload().order_reference];") == [
        "OVERRIDE", "PO-1"]
    data(f"c.inv.client_id = {ids[1]};")
    WebDriverWait(browser, 5).until(lambda d: data("return c.inv.buyer_reference;") == "REF-B")
    assert not data("return c.pendingPrefill && 'buyer_reference' in c.pendingPrefill;")
    assert U("invoice.einvoice_refs_hint") in browser.find_element(By.TAG_NAME, "body").text
    # EN 16931 codes in the tooltips of the fields the XML is built from;
    # an existing tooltip keeps its text and gets the code as a 2nd line
    assert {"BG-7", "BT-2", "BT-9", "BT-10", "BT-13", "BT-146", "BT-153", "BT-109",
            "BT-118, BT-151, BT-120"} <= set(codes())
    first, second = due_title().split("\n")
    assert first and "EN 16931" not in first and second.endswith(": BT-9")
    assert not browser.find_elements(By.CSS_SELECTOR, ".badge.einvoice-bt")
    assert severe_console(browser) == []


def test_buyer_reference_defaults_to_dash(server, browser, testapp, client_payload):
    """A client without a default buyer reference prefills "-" (XRechnung
    needs a non-empty BT-10; B2B buyers often have none) - only while
    e-invoicing is on. A client WITH a default gets its own value; the
    "-" is sent like a typed value."""
    from .test_einvoice import enable_einvoice

    token = login(testapp)
    plain, with_ref = [testapp.post_json(
        "/api/clients", dict(client_payload, name=name, email="x@example.org",
                             buyer_reference=ref),
        headers=api_headers(token), status=201).json["id"]
        for name, ref in (("A GmbH", None), ("B GmbH", "REF-B"))]

    el, data = _new_invoice_form(browser, server)
    WebDriverWait(browser, 10).until(lambda d: data("return c.loading === false;"))
    data(f"c.inv.client_id = {plain};")
    WebDriverWait(browser, 5).until(lambda d: data("return !!c.client;"))
    assert data("return c.inv.buyer_reference;") == ""  # e-invoicing off
    data("c._leaving = true;")  # leave the modified form without the guard

    enable_einvoice(testapp, token)
    browser.get(server + "/invoices/new")
    sel = 'input[x-model="inv.buyer_reference"]'
    WebDriverWait(browser, 10).until(lambda d: d.find_elements(By.CSS_SELECTOR, sel))
    el = browser.find_element(By.CSS_SELECTOR, sel)
    data = lambda js: browser.execute_script(
        "const c = Alpine.$data(arguments[0]);" + js, el)
    WebDriverWait(browser, 10).until(lambda d: data("return c.loading === false;"))
    for client_id, expected in ((plain, "-"), (with_ref, "REF-B"), (plain, "-")):
        data(f"c.inv.client_id = {client_id};")
        WebDriverWait(browser, 5).until(
            lambda d: d.find_element(By.CSS_SELECTOR, sel).get_attribute("value") == expected)
    assert data("return c.payload().buyer_reference;") == "-"
    assert severe_console(browser) == []


def _open_draft(browser, server, draft_id):
    browser.get(f"{server}/invoices/new?draft={draft_id}")
    sel = 'textarea[x-model="inv.footer"]'
    WebDriverWait(browser, 10).until(lambda d: d.find_elements(By.CSS_SELECTOR, sel))
    el = browser.find_element(By.CSS_SELECTOR, sel)
    data = lambda js: browser.execute_script(
        "const c = Alpine.$data(arguments[0]);" + js, el)
    WebDriverWait(browser, 10).until(
        lambda d: data("return c.loading === false && !!c.inv.client_id;"))
    return data


def _menu_action(browser, action):
    """Open the split button's menu and click its alternative."""
    item = browser.find_element(By.CSS_SELECTOR, f'[data-action="{action}"]')
    toggle = item.find_element(By.XPATH, "ancestor::div[contains(@class,'btn-group')][1]"
                                         "/button[contains(@class,'dropdown-toggle')]")
    # below the fold of the headless viewport; scroll INSTANTLY - Bootstrap
    # enables smooth scrolling, and a click mid-animation hits the wrong spot
    browser.execute_script(
        "arguments[0].scrollIntoView({block: 'center', behavior: 'instant'})", toggle)
    toggle.click()
    WebDriverWait(browser, 5).until(lambda d: item.is_displayed())
    item.click()


def test_draft_split_buttons(server, browser, testapp, client_payload):
    """From an open draft, the split arrows offer the alternatives:
    "save as new draft" leaves the open draft as stored, and "issue,
    keep draft" issues the form's content as a NEW invoice while the
    draft row survives unchanged. The plain buttons keep their meaning
    (and the arrows only exist when a draft is open)."""
    token = login(testapp)
    client_id = testapp.post_json("/api/clients", client_payload,
                                  headers=api_headers(token), status=201).json["id"]
    draft = testapp.post_json(
        "/api/invoices/drafts", invoice_payload(client_id, footer="Stencil"),
        headers=api_headers(token), status=201).json
    drafts = lambda: testapp.get("/api/invoices/drafts").json

    browser_login(browser, server)
    browser.get(server + "/invoices/new")
    WebDriverWait(browser, 10).until(
        lambda d: d.find_elements(By.CSS_SELECTOR, 'textarea[x-model="inv.footer"]'))
    assert not browser.find_elements(By.CSS_SELECTOR, '[data-action="issue-keep-draft"]')

    # save as NEW draft: the open draft keeps its content
    data = _open_draft(browser, server, draft["id"])
    data("c.inv.footer = 'Variant';")
    _menu_action(browser, "save-as-new-draft")
    WebDriverWait(browser, 10).until(lambda d: len(drafts()) == 2)
    footers = sorted(d["footer"] for d in drafts())
    assert footers == ["Stencil", "Variant"]

    # issue, KEEP the draft: a new invoice, the draft as stored (the
    # form's unsaved edit goes into the invoice only)
    data = _open_draft(browser, server, draft["id"])
    data("c.inv.footer = 'Issued text';")
    browser.execute_script("window.confirm = () => true;")
    _menu_action(browser, "issue-keep-draft")
    WebDriverWait(browser, 10).until(lambda d: "/invoices/new" not in d.current_url)
    issued_id = int(browser.current_url.rstrip("/").rsplit("/", 1)[1])
    issued = testapp.get(f"/api/invoices/{issued_id}").json
    assert issued["draft"] is False and issued["footer"] == "Issued text"
    kept = testapp.get(f"/api/invoices/{draft['id']}").json
    assert kept["draft"] is True and kept["footer"] == "Stencil"
    assert severe_console(browser) == []


def test_draft_due_date_is_decided_afresh(server, browser, testapp, client_payload):
    """Intended, not a lost setting (user decision 2026-12-05): opening a
    draft ignores its stored due date AND its on/off - the checkbox
    follows the profile default, the date is the issue date plus the
    payment days, like a fresh invoice. With the profile default off,
    re-ticking the box must not resurrect the stored (stale) date."""
    from .test_settings import _current_settings

    token = login(testapp)
    cid = testapp.post_json("/api/clients", client_payload,
                            headers=api_headers(token), status=201).json["id"]

    def draft(due):
        p = invoice_payload(cid, footer="x")
        p["date_due"] = due
        return testapp.post_json("/api/invoices/drafts", p,
                                 headers=api_headers(token), status=201).json["id"]

    fresh = "return [c.dueEnabled, c.inv.date_due === isoAddDays(c.inv.date_issued, c.paymentDays)];"
    browser_login(browser, server)
    for due in (None, "2026-01-15"):
        data = _open_draft(browser, server, draft(due))
        assert data(fresh) == [True, True], due

    body = _current_settings(testapp)
    body["default_due_notice"] = False
    testapp.put_json("/api/user", body, headers=api_headers(token), status=200)
    data = _open_draft(browser, server, draft("2026-01-15"))
    assert data("return [c.dueEnabled, c.payload().date_due];") == [False, None]
    data("c.dueEnabled = true;")
    WebDriverWait(browser, 5).until(lambda d: data(fresh) == [True, True])
    assert severe_console(browser) == []


def test_edit_issued_saves_as_new_draft(server, browser, testapp, client_payload):
    """Editing an issued invoice offers "save as new draft": the form's
    content becomes a separate draft, the issued invoice stays exactly as
    it was (number, content, still issued). Cancellations get no draft
    button."""
    token = login(testapp)
    client_id = testapp.post_json("/api/clients", client_payload,
                                  headers=api_headers(token), status=201).json["id"]
    issued = testapp.post_json("/api/invoices", invoice_payload(client_id, footer="Issued"),
                               headers=api_headers(token), status=201).json
    drafts = lambda: testapp.get("/api/invoices/drafts").json

    browser_login(browser, server)
    browser.get(f"{server}/invoices/new?edit={issued['id']}")
    sel = 'textarea[x-model="inv.footer"]'
    WebDriverWait(browser, 10).until(lambda d: d.find_elements(By.CSS_SELECTOR, sel))
    el = browser.find_element(By.CSS_SELECTOR, sel)
    data = lambda js: browser.execute_script("const c = Alpine.$data(arguments[0]);" + js, el)
    WebDriverWait(browser, 10).until(lambda d: data("return c.inv.footer;") == "Issued")
    button = browser.find_element(By.CSS_SELECTOR, '[data-action="save-draft"]')
    assert button.is_displayed() and button.text == U("invoice.save_as_new_draft")

    data("c.inv.footer = 'Reworked';")
    browser.execute_script("arguments[0].scrollIntoView({block: 'center', behavior: 'instant'})", button)
    button.click()
    WebDriverWait(browser, 10).until(lambda d: len(drafts()) == 1)
    assert drafts()[0]["footer"] == "Reworked"
    after = testapp.get(f"/api/invoices/{issued['id']}").json
    assert (after["draft"], after["number"], after["footer"]) == (False, issued["number"], "Issued")

    browser.get(f"{server}/invoices/new?cancels={issued['id']}")
    WebDriverWait(browser, 10).until(lambda d: d.find_elements(By.CSS_SELECTOR, sel))
    assert not browser.find_element(By.CSS_SELECTOR, '[data-action="save-draft"]').is_displayed()
    assert severe_console(browser) == []


def test_keep_draft_issue_from_periodic_template_warns(server, browser, testapp, db,
                                                      client_payload):
    """A periodic's template keeps its main issue button disabled; the
    keep-draft alternative is allowed after ONE warning about the
    billing cycle (it replaces the plain confirm), and the template stays
    the periodic's draft."""
    from .test_periodics import _seed_periodic

    _seed_periodic(db, testapp, client_payload)
    template = [d for d in testapp.get("/api/invoices/drafts").json if d.get("periodic_name")][0]
    browser_login(browser, server)
    data = _open_draft(browser, server, template["id"])
    assert data("return c.periodicName;") == "Retainer"

    # cancelled: exactly the periodic warning, nothing issued
    browser.execute_script(
        "window.__asked = []; window.confirm = (m) => { window.__asked.push(m); return false; };")
    _menu_action(browser, "issue-keep-draft")
    assert browser.execute_script("return window.__asked;") == [
        U("confirm.issue_keep_periodic").replace("{name}", "Retainer")]
    assert "/invoices/new" in browser.current_url

    browser.execute_script("window.confirm = () => true;")
    _menu_action(browser, "issue-keep-draft")
    WebDriverWait(browser, 10).until(lambda d: "/invoices/new" not in d.current_url)
    still = [d for d in testapp.get("/api/invoices/drafts").json if d["id"] == template["id"]]
    assert still and still[0]["periodic_name"] == "Retainer"
    assert severe_console(browser) == []


def test_vat_check_refusal_is_shown_not_generic(server, browser, testapp):
    """The vat-check refusals are vat_id FIELD errors; the invoice form has
    no vat_id field, so it showed only "please correct the fields below"
    pointing at nothing. The message itself must reach the banner. The
    BZSt call is stubbed - no outbound request from tests."""
    token = login(testapp)
    cid = testapp.post_json(
        "/api/clients",
        {"entity": 0, "name": "Inland GmbH", "street": "S", "house_nr": "1",
         "zip_code": "1", "city": "H", "country_id": "DE", "vat_id": "DE999999999"},
        headers=api_headers(token), status=201).json["id"]
    el, data = _new_invoice_form(browser, server)
    browser.execute_script("window.evatrQuery = async () => ({status: 'evatr-0000'});")
    data(f"c.inv.client_id = {cid};")
    WebDriverWait(browser, 5).until(lambda d: data("return !!c.client;"))
    data("c.verifyClientVat();")  # the button is hidden for DE ids; the
    # server refusal is what is under test
    WebDriverWait(browser, 5).until(lambda d: data("return c.error;"))
    error = data("return c.error;")
    assert error != U("error.validation")
    assert "BZSt" in error or "German" in error
    assert severe_console(browser) == [] or all(
        "422" in e["message"] for e in severe_console(browser))


def test_vat_check_refusal_without_verdict_is_worded(server, browser, testapp):
    """A BZSt answer without a verdict (here: malformed query) is shown in
    the category's own words, not as a stored "failed" badge. BZSt call
    stubbed - no outbound request from tests."""
    token = login(testapp)
    cid = testapp.post_json(
        "/api/clients",
        {"entity": 0, "name": "Café SARL", "street": "Rue", "house_nr": "3",
         "zip_code": "75002", "city": "Paris", "country_id": "FR",
         "vat_id": "FR12345678901"},
        headers=api_headers(token), status=201).json["id"]
    el, data = _new_invoice_form(browser, server)
    browser.execute_script("window.evatrQuery = async () => ({status: 'evatr-0005'});")
    data(f"c.inv.client_id = {cid};")
    WebDriverWait(browser, 5).until(lambda d: data("return !!c.client;"))
    data("c.verifyClientVat();")
    WebDriverWait(browser, 5).until(lambda d: data("return c.error;"))
    expected = U("vatcheck.refused.malformed").replace("{code}", "evatr-0005")
    assert data("return c.error;") == expected
    assert not data("return c.client.vat_check_status;")


# verbatim answers of the Swiss UID register (ValidateVatNumber),
# captured 2026-12-03 with the service's synthetic sample number
UID_CH_FALSE = '<s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/"><s:Body xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" xmlns:xsd="http://www.w3.org/2001/XMLSchema"><ValidateVatNumberResponse xmlns="http://www.uid.admin.ch/xmlns/uid-wse"><ValidateVatNumberResult>false</ValidateVatNumberResult></ValidateVatNumberResponse></s:Body></s:Envelope>'
UID_CH_FAULT = '<s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/"><s:Body><s:Fault><faultcode>s:Client</faultcode><faultstring xml:lang="de-CH">Data_validation_failed</faultstring><detail><businessFault xmlns="http://www.uid.admin.ch/xmlns/uid-wse" xmlns:xsd="http://www.w3.org/2001/XMLSchema" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"><operation xmlns="http://www.uid.admin.ch/xmlns/uid-wse-shared/2">Data validation</operation><error xmlns="http://www.uid.admin.ch/xmlns/uid-wse-shared/2">Data_validation_failed</error><errorDetail xmlns="http://www.uid.admin.ch/xmlns/uid-wse-shared/2">Invalid input format. Accepted format: \'CHE123456789\' or \'CHE-123.456.789\' with optional MWST/TVA/IVA extension</errorDetail></businessFault></detail></s:Fault></s:Body></s:Envelope>'


def test_vat_check_routing_and_swiss_register_parsing(server, browser, testapp):
    """Prefix decides the register: EU (not DE) -> BZSt eVatR, CHE ->
    Swiss UID register, anything else -> no check. The SOAP answers are
    parsed from REAL captured bodies; fetch is stubbed (no outbound
    request from tests) and the request must carry CHE + 9 digits."""
    el, data = _new_invoice_form(browser, server)
    routes = browser.execute_script(
        "return ['FR 40 303.265.045','el123456789','XI123456789','DE123456789',"
        "'CHE-123.456.789 MWST','GB123456789','',null].map(vatCheckRoute);")
    assert routes == ["evatr", "evatr", "evatr", None, "uid-ch", None, None, None]
    result = browser.execute_async_script("""
        const done = arguments[arguments.length - 1];
        const bodies = {t: arguments[0].replace('false<', 'true<'), f: arguments[0], x: arguments[1]};
        const sent = [];
        window.fetch = async (url, opts) => { sent.push(opts.body);
            return { text: async () => bodies[sent.length === 1 ? 't' : sent.length === 2 ? 'f' : 'x'] }; };
        (async () => {
            const out = [];
            for (const id of ['CHE-123.456.789 MWST', 'CHE123456789', 'CHE123456789TVA'])
                out.push(await uidChQuery(id));
            done({out, sent});
        })();
    """, UID_CH_FALSE, UID_CH_FAULT)
    out, sent = result["out"], result["sent"]
    assert out[0] == {"service": "uid-ch", "vatNumber": "CHE123456789", "result": True}
    assert out[1] == {"service": "uid-ch", "vatNumber": "CHE123456789", "result": False}
    assert out[2] == {"service": "uid-ch", "vatNumber": "CHE123456789",
                      "fault": "Data_validation_failed"}
    assert all("<vatNumber>CHE123456789</vatNumber>" in b for b in sent)


def test_adding_item_does_not_warn_about_unrelated_prose(server, browser, testapp):
    """Adding an item legitimately recomputes only the BODY default (the
    lump-sum vs items variant) - it must not drag other hand-edited
    prose fields into the prefill-conflict dialog: it shipped raising
    the modal for footer/payment terms/signature whenever those
    differed from their defaults."""
    browser_login(browser, server)
    browser.get(server + "/invoices/new")
    WebDriverWait(browser, 10).until(
        lambda d: d.find_element(By.CSS_SELECTOR, 'textarea[x-model="inv.footer"]').get_attribute("value")
    )
    footer = browser.find_element(By.CSS_SELECTOR, 'textarea[x-model="inv.footer"]')
    footer.clear()
    footer.send_keys("Handwritten footer")
    WebDriverWait(browser, 5).until(
        lambda d: d.execute_script(
            "return Alpine.$data(arguments[0]).inv.footer", footer
        ) == "Handwritten footer"
    )

    add = browser.find_element(
        By.XPATH, f"//button[contains(., {U('invoice.add_item')!r})]")
    browser.execute_script("arguments[0].click()", add)
    WebDriverWait(browser, 5).until(
        lambda d: len(d.find_elements(By.CSS_SELECTOR, "tbody tr")) == 1
    )

    state = lambda: browser.execute_script(
        "return [document.getElementById('modal_prefill').classList.contains('show'),"
        " Alpine.$data(arguments[0]).pendingPrefill]", footer
    )
    shown, pending = state()
    assert not shown and not pending, (
        f"adding an item raised the prefill-conflict dialog ({pending!r})"
    )
    assert footer.get_attribute("value") == "Handwritten footer"

    # deleting the item runs the same items.length watcher - same contract
    browser.execute_script(
        "arguments[0].click()",
        browser.find_element(
            By.CSS_SELECTOR, f"tbody tr button[title='{U('common.remove')}']"),
    )
    WebDriverWait(browser, 5).until(
        lambda d: len(d.find_elements(By.CSS_SELECTOR, "tbody tr")) == 0
    )
    shown, pending = state()
    assert not shown and not pending, (
        f"deleting an item raised the prefill-conflict dialog ({pending!r})"
    )
    assert footer.get_attribute("value") == "Handwritten footer"
    assert severe_console(browser) == []


def test_edit_as_new_preserves_disabled_prose(server, browser, testapp, client_payload):
    """'Edit as new' must carry the per-field prose opt-out over from the
    source invoice: a field deliberately left empty arrives deselected
    and empty - it shipped re-enabled and re-filled with the l10n
    default by the prefill chain (the opt-out state was restored in the
    edit/draft branches but not in the from= branch)."""
    token = login(testapp)
    client_id = testapp.post_json(
        "/api/clients", client_payload, headers=api_headers(token), status=201
    ).json["id"]
    created = testapp.post_json(
        "/api/invoices",
        invoice_payload(client_id, salutation=""),  # deliberately none
        headers=api_headers(token),
        status=201,
    ).json

    browser_login(browser, server)
    browser.get(f"{server}/invoices/new?from={created['id']}")
    # the async prefill is done once the body text arrived
    WebDriverWait(browser, 10).until(
        lambda d: d.execute_script(
            "return document.querySelector('textarea[x-model=\"inv.body\"]')?.value"
        ) == "For services rendered."
    )
    state = browser.execute_script(
        "return ["
        "document.getElementById('prose_salutation').checked,"
        "document.querySelector('input[x-model=\"inv.salutation\"]').value,"
        "document.getElementById('prose_body').checked]"
    )
    assert state == [False, "", True], (
        "deselected prose field must stay deselected and empty, got "
        f"checked={state[0]!r} value={state[1]!r} (body checked={state[2]!r})"
    )
    assert severe_console(browser) == []


def test_edit_as_new_copies_the_einvoice_references(server, browser, testapp, client_payload):
    """'Edit as new' takes the e-invoice references over like every other
    field - the order number was once cleared on copies (changed
    2026-12-05: no special treatment)."""
    from .test_einvoice import einvoice_client, enable_einvoice, gbrief_payload

    token = login(testapp)
    client = einvoice_client(testapp, token, client_payload, email="a@example.org")
    enable_einvoice(testapp, token)
    src = testapp.post_json(
        "/api/invoices", gbrief_payload(client["id"], amount_desc="A",
                                        buyer_reference="OWN-REF", order_reference="PO-7"),
        headers=api_headers(token), status=201).json

    browser_login(browser, server)
    browser.get(f"{server}/invoices/new?from={src['id']}")
    sel = 'input[x-model="inv.order_reference"]'
    WebDriverWait(browser, 10).until(lambda d: d.find_elements(By.CSS_SELECTOR, sel))
    read = lambda: [browser.find_element(By.CSS_SELECTOR, f'input[x-model="inv.{f}"]')
                    .get_attribute("value") for f in ("buyer_reference", "order_reference")]
    WebDriverWait(browser, 10).until(lambda d: read() == ["OWN-REF", "PO-7"])
    assert severe_console(browser) == []


def test_internal_comment_ui(server, browser, testapp, client_payload):
    """The internal note's UI half (the API half lives in test_invoices):
    form textarea present, detail page shows the note card, list row
    carries the presence badge with the note as tooltip."""
    token = login(testapp)
    client_id = testapp.post_json(
        "/api/clients", client_payload, headers=api_headers(token), status=201
    ).json["id"]
    created = testapp.post_json(
        "/api/invoices",
        invoice_payload(client_id, comment="call before dunning"),
        headers=api_headers(token),
        status=201,
    ).json

    browser_login(browser, server)

    # form: the field exists and is bound
    browser.get(server + "/invoices/new")
    WebDriverWait(browser, 10).until(
        lambda d: d.find_element(By.ID, "internal_comment")
    )

    # detail: the note card is visible with the text
    browser.get(f"{server}/invoices/{created['id']}")
    WebDriverWait(browser, 10).until(
        lambda d: any(
            e.is_displayed() and "call before dunning" in e.text
            for e in d.find_elements(By.CSS_SELECTOR, ".card-body")
        )
    )

    # list: the presence badge, tooltip = the note itself
    browser.get(server + "/invoices")
    WebDriverWait(browser, 10).until(
        lambda d: any(
            b.is_displayed() and b.get_attribute("title") == "call before dunning"
            for b in d.find_elements(By.CSS_SELECTOR, ".invoice-row-state .badge")
        )
    )
    assert visible_errors(browser) == []
    assert severe_console(browser) == []


def test_reminder_preset_prefills_composer(server, browser, testapp, client_payload):
    """The composer's preset prefill contract: a preset field that is
    absent falls through to the built-in wording (the editor's
    three-state contract) - never an empty field; and the printed
    subject comes from the preset's SUBJECT string, not its catalog
    name."""
    token = login(testapp)
    client_id = testapp.post_json(
        "/api/clients", client_payload, headers=api_headers(token), status=201
    ).json["id"]
    # overdue on purpose (issued last week, due yesterday - the due date
    # must not precede the invoice date): the composer's controls are
    # disabled until the invoice is actually overdue
    from datetime import date, timedelta
    week_ago = (date.today() - timedelta(days=7)).isoformat()
    created = testapp.post_json(
        "/api/invoices",
        invoice_payload(
            client_id,
            date_issued=week_ago,
            date_service_start=week_ago,
            date_service_end=week_ago,
            date_due=(date.today() - timedelta(days=1)).isoformat(),
        ),
        headers=api_headers(token),
        status=201,
    ).json
    bare = testapp.post_json(
        "/api/text-presets",
        {"name": "1. Mahnung", "language": "de", "reminder": True, "strings": {}},
        headers=api_headers(token), status=201,
    ).json
    subjected = testapp.post_json(
        "/api/text-presets",
        {"name": "Letzte Warnung (intern)", "language": "de", "reminder": True,
         "strings": {"subject": "2. Mahnung - letzte Frist"}},
        headers=api_headers(token), status=201,
    ).json
    defaults = testapp.get("/api/refdata", status=200).json["prose_defaults"]
    assert defaults["reminder_body"] and defaults["reminder_name"]

    browser_login(browser, server)
    browser.get(f"{server}/invoices/{created['id']}")

    def trigger(d):
        shown = [b for b in d.find_elements(By.CSS_SELECTOR, "button")
                 if b.text.startswith(U("reminder.create")) and b.is_displayed()]
        return shown[0] if shown else False

    # JS click: the button sits below the fold of the headless viewport
    browser.execute_script(
        "arguments[0].click()", WebDriverWait(browser, 10).until(trigger)
    )
    WebDriverWait(browser, 10).until(
        lambda d: d.find_element(
            By.CSS_SELECTOR, 'select[x-model="notice.presetId"]'
        ).is_displayed()
    )

    # live form values: .value, never .text (reads the original HTML)
    def field(selector):
        return browser.execute_script(
            f"return document.querySelector('{selector}').value")

    from selenium.webdriver.support.ui import Select
    picker = Select(browser.find_element(
        By.CSS_SELECTOR, 'select[x-model="notice.presetId"]'
    ))

    # bare preset: body AND subject fall back to the catalog wording -
    # in particular the subject does NOT fall back to the preset's name
    picker.select_by_visible_text(bare["name"])
    WebDriverWait(browser, 10).until(
        lambda d: field('textarea[x-model="notice.body"]') == defaults["reminder_body"]
    )
    assert field('input[x-model="notice.name"]') == defaults["reminder_name"]

    # a defined subject wins
    picker.select_by_visible_text(subjected["name"])
    WebDriverWait(browser, 10).until(
        lambda d: field('input[x-model="notice.name"]') == "2. Mahnung - letzte Frist"
    )
    # the overdue hint (alert-danger by design) is EXPECTED on this
    # deliberately overdue invoice - it must also be the only one
    assert visible_errors(browser) == [U("reminder.due_hint")]
    assert severe_console(browser) == []


def test_reminder_without_due_date(server, browser, testapp, client_payload):
    """On an invoice without a due date the composer starts from the
    variant that names no due date (the built-in one printed "zum ****
    fällig"), and flags ::date_due:: in a hand-written or preset body."""
    from datetime import date, timedelta

    token = login(testapp)
    client_id = testapp.post_json(
        "/api/clients", client_payload, headers=api_headers(token), status=201
    ).json["id"]
    issued = (date.today() - timedelta(days=40)).isoformat()
    inv = testapp.post_json(
        "/api/invoices",
        invoice_payload(client_id, with_due_date=False, date_issued=issued,
                        date_service_start=issued, date_service_end=issued),
        headers=api_headers(token), status=201,
    ).json
    assert inv["date_due"] is None
    defaults = testapp.get("/api/refdata", status=200).json["prose_defaults"]
    assert defaults["reminder_body_no_due"] != defaults["reminder_body"]

    browser_login(browser, server)
    browser.get(f"{server}/invoices/{inv['id']}")
    sel = 'textarea[x-model="notice.body"]'
    WebDriverWait(browser, 10).until(lambda d: d.find_elements(By.CSS_SELECTOR, sel))
    el = browser.find_element(By.CSS_SELECTOR, sel)
    data = lambda js: browser.execute_script(
        "const c = Alpine.$data(arguments[0]);" + js, el)
    WebDriverWait(browser, 10).until(lambda d: data("return !!c.inv && !!c.inv.id;"))
    data("c.openReminderForm();")
    WebDriverWait(browser, 5).until(
        lambda d: data("return c.notice.body;") == defaults["reminder_body_no_due"])
    assert data("return c.noticeGaps;") == []

    data("c.notice.body = 'Fällig war ::date_due::.';")
    gap = U("placeholder.empty_date_due").replace("{fields}", U("prose.body_short"))
    WebDriverWait(browser, 5).until(lambda d: data("return c.noticeGaps;") == [gap])
    shown = browser.find_element(By.CSS_SELECTOR, ".placeholder-gaps")
    assert shown.is_displayed() and gap in shown.text
    assert severe_console(browser) == []


def test_client_form_saves_without_email(server, browser, testapp):
    """Email is optional: the form must submit an untouched email field
    as null, not as "" (which the Email validator rightly rejects) -
    the bug made email LOOK required."""
    login(testapp)
    browser_login(browser, server)
    browser.get(server + "/clients/new")
    WebDriverWait(browser, 10).until(
        lambda d: d.find_element(By.CSS_SELECTOR, 'input[x-model="client.name"]')
    )
    for model, value in (("client.name", "Mailless GmbH"),
                         ("client.street", "Weg"), ("client.house_nr", "1"),
                         ("client.zip_code", "1"), ("client.city", "Ort")):
        browser.execute_script(f"""
          const el = document.querySelector('input[x-model="{model}"]');
          el.value = {value!r}; el.dispatchEvent(new Event('input'));
        """)
    browser.execute_script(
        "[...document.querySelectorAll('button')]"
        ".find(b => b.textContent.trim() === arguments[0]).click()", U("common.save"))
    WebDriverWait(browser, 10).until(lambda d: d.current_url.endswith("/clients"))
    clients = testapp.get("/api/clients", status=200).json
    created = next(c for c in clients if c["name"] == "Mailless GmbH")
    assert created["email"] is None


# the outbound eVatR call originates IN THE BROWSER (the server stays
# offline); stubbing window.fetch for exactly that URL keeps the suite
# offline while everything else (the app's own api() calls) passes
# through untouched
EVATR_FETCH_STUB = """
  const canned = arguments[0];
  const orig = window.fetch;
  window.fetch = (url, opts) => {
    if (String(url).startsWith("https://api.evatr")) {
      window.__evatrPayload = JSON.parse(opts.body);
      return Promise.resolve(new Response(JSON.stringify(canned)));
    }
    return orig(url, opts);
  };
"""


def test_vat_check_button_and_badge(server, browser, testapp):
    """The eVatR verify button (client editor) saves, queries the BZSt
    from the browser, submits the response and renders the verdict
    badge; the invoice form shows the persisted badge for the selected
    client. The browser's outbound call is stubbed - the suite stays
    strictly offline."""
    canned = {"id": "ev-b1", "anfrageZeitpunkt": "2026-07-13T12:00:00",
              "status": "evatr-0000", "ergFirmenname": "A",
              "ergStrasse": "B", "ergPlz": "A", "ergOrt": "A"}
    token = login(testapp)
    client = testapp.post_json("/api/clients", {
        "entity": 0, "name": "Fromage SARL", "street": "Rue", "house_nr": "9",
        "zip_code": "75002", "city": "Paris", "country_id": "FR",
        "vat_id": "FR12345678901",
    }, headers=api_headers(token), status=201).json

    browser_login(browser, server)
    browser.get(f"{server}/clients/{client['id']}/edit")
    browser.execute_script(EVATR_FETCH_STUB, canned)
    find_button = (
        "return [...document.querySelectorAll('button')]"
        ".find(b => b.textContent.trim() === arguments[0]) || null")
    WebDriverWait(browser, 10).until(
        lambda d: d.execute_script(find_button, U("vatcheck.button")))
    button = browser.execute_script(find_button, U("vatcheck.button"))
    assert button.is_displayed()
    button.click()
    badge_prefix = U("vatcheck.unverified").split("{date}")[0].strip()
    WebDriverWait(browser, 10).until(lambda d: badge_prefix in d.find_element(
        By.CSS_SELECTOR, ".badge.text-bg-warning").text)
    badge = browser.find_element(By.CSS_SELECTOR, ".badge.text-bg-warning")
    # tooltip names the mismatching register field
    title = badge.get_attribute("title")
    assert U("vatcheck.field.street") in title
    assert U("vatcheck.letter.B") in title
    # the browser built the qualified query from the STORED client data
    payload = browser.execute_script("return window.__evatrPayload")
    assert payload["angefragteUstid"] == "FR12345678901"
    assert payload["anfragendeUstid"]  # alice's own USt-IdNr.
    assert payload["firmenname"] == "Fromage SARL"
    assert payload["strasse"] == "Rue 9"
    assert payload["ort"] == "Paris"
    assert not severe_console(browser)
    assert not visible_errors(browser)

    # invoice form: selecting the client surfaces the persisted verdict
    browser.get(server + "/invoices/new")
    WebDriverWait(browser, 10).until(
        lambda d: d.find_element(By.CSS_SELECTOR, "select.form-select option[value]"))
    browser.execute_script("""
      const sel = document.querySelector('select[x-model\\\\.number="inv.client_id"]');
      sel.value = arguments[0]; sel.dispatchEvent(new Event('change'));
    """, str(client["id"]))
    WebDriverWait(browser, 10).until(lambda d: badge_prefix in d.find_element(
        By.CSS_SELECTOR, ".badge.text-bg-warning").text)
    assert not severe_console(browser)


def test_send_email_attachment_choice(server, browser, testapp, client_payload, monkeypatch):
    """E-invoices: the e-mail dialog offers the parts the download menu
    offers - hybrid PDF and XRechnung XML, both ticked by default; with
    none ticked Send is disabled. The ticked choice is what goes out.
    Plain invoices show no choice (one document)."""
    from ims.services import email as em

    from .test_einvoice import einvoice_client, enable_einvoice, gbrief_payload
    from .test_email import FakeSMTP, _configure_smtp

    FakeSMTP.instances = []
    monkeypatch.setattr(em.smtplib, "SMTP", FakeSMTP)
    token = login(testapp)
    _configure_smtp(testapp, token)
    enable_einvoice(testapp, token)
    client = einvoice_client(testapp, token, client_payload, email="ap@example.org")
    inv = testapp.post_json(
        "/api/invoices", gbrief_payload(client["id"], amount_desc="Beratung"),
        headers=api_headers(token), status=201).json

    browser_login(browser, server)
    browser.get(f"{server}/invoices/{inv['id']}")
    send = WebDriverWait(browser, 10).until(
        lambda d: d.find_element(
            By.XPATH, f"//button[contains(., {U('detail.send_email')!r})]"))
    browser.execute_script("arguments[0].click()", send)
    WebDriverWait(browser, 5).until(
        lambda d: "show" in d.find_element(By.ID, "modal_email").get_attribute("class"))
    to = browser.find_element(By.CSS_SELECTOR, '#modal_email input[x-model="email.to"]')
    WebDriverWait(browser, 5).until(lambda d: to.get_attribute("value") == "ap@example.org")

    pdf = browser.find_element(By.ID, "email_attach_document")
    xml = browser.find_element(By.ID, "email_attach_xml")
    assert pdf.is_displayed() and pdf.is_selected() and xml.is_selected()
    # each choice explains the standard it follows and where it is accepted
    parent = lambda e: e.find_element(By.XPATH, "..")
    assert parent(pdf).get_attribute("title") == U("email.attach_document_hint")
    assert parent(xml).get_attribute("title") == U("email.attach_xml_hint")
    group_label = browser.find_element(
        By.XPATH, f"//div[@id='modal_email']//label[normalize-space()={U('email.attachments')!r}]")
    assert group_label.get_attribute("title") == U("email.attachments_hint")
    submit = browser.find_element(
        By.XPATH, f"//div[@id='modal_email']//button[contains(., {U('email.send')!r})]")
    none_hint = browser.find_element(
        By.XPATH, f"//div[@id='modal_email']//div[contains(@class, 'form-text') and contains(., {U('email.attachments_none')!r})]")
    assert submit.is_enabled() and not none_hint.is_displayed()

    browser.execute_script("arguments[0].click()", pdf)
    browser.execute_script("arguments[0].click()", xml)
    # both follow the same value but update in separate Alpine effects
    WebDriverWait(browser, 5).until(
        lambda d: not submit.is_enabled() and none_hint.is_displayed())

    browser.execute_script("arguments[0].click()", xml)  # XML only
    WebDriverWait(browser, 5).until(lambda d: submit.is_enabled())
    browser.execute_script("arguments[0].click()", submit)
    WebDriverWait(browser, 10).until(lambda d: any(i.sent for i in FakeSMTP.instances))
    msg = next(i for i in FakeSMTP.instances if i.sent).sent[0]
    assert [p.get_filename() for p in msg.iter_attachments()] == [
        f"{inv['number']}-xrechnung.xml"]
    assert severe_console(browser) == []


def test_send_email_offers_no_choice_for_plain_invoices(server, browser, testapp):
    from .test_email import _configure_smtp, _issue

    token = login(testapp)
    _configure_smtp(testapp, token)
    _, inv = _issue(testapp, token)
    browser_login(browser, server)
    browser.get(f"{server}/invoices/{inv['id']}")
    send = WebDriverWait(browser, 10).until(
        lambda d: d.find_element(
            By.XPATH, f"//button[contains(., {U('detail.send_email')!r})]"))
    browser.execute_script("arguments[0].click()", send)
    WebDriverWait(browser, 5).until(
        lambda d: "show" in d.find_element(By.ID, "modal_email").get_attribute("class"))
    to = browser.find_element(By.CSS_SELECTOR, '#modal_email input[x-model="email.to"]')
    WebDriverWait(browser, 5).until(lambda d: to.get_attribute("value") == "billing@acme.de")
    assert not browser.find_element(By.ID, "email_attach_document").is_displayed()
    submit = browser.find_element(
        By.XPATH, f"//div[@id='modal_email']//button[contains(., {U('email.send')!r})]")
    assert submit.is_enabled()
    assert severe_console(browser) == []
