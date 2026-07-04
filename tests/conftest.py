import re
from datetime import date

import pytest
import transaction
from webtest import TestApp

from ims import main
from ims.models import Base, User, get_engine, get_session_factory, get_tm_session
from ims.security import hash_password

PASSWORD = "test-password-123"
# argon2 hashing is deliberately slow; hash once for all test users
PASSWORD_HASH = hash_password(PASSWORD)

CSRF_RE = re.compile(r'name="csrf-token" content="([^"]+)"')


@pytest.fixture
def settings(tmp_path):
    return {
        "sqlalchemy.url": f"sqlite:///{tmp_path}/test.sqlite",
        "auth.secret": "test-auth-secret",
        "session.secret": "test-session-secret",
    }


def make_user(username: str, *, set_up: bool = True, admin: bool = False) -> User:
    user = User(username=username, password_hash=PASSWORD_HASH, admin=admin)
    if set_up:
        user.name = "Mustermann"
        user.name_first = "Max"
        user.entity = 1
        user.street = "Musterweg"
        user.house_nr = "1"
        user.zip_code = "12345"
        user.city = "Berlin"
        user.country_id = "DE"
        user.email = "max@example.org"
        user.tax_number = "12/345/67890"
        user.vat_id = "DE123456789"
        user.currency = "EUR"
        user.vats_id = "DE"
        user.invoice_nr_generator_id = "e4a7e4c8"
        user.locale_interface = "de_DE"
        user.locale_invoices = "de_DE"
        user.date_businessyear_start = date(date.today().year, 1, 1)
        user.defaults = {}
    return user


@pytest.fixture
def app(settings):
    wsgi_app = main({}, **settings)
    engine = get_engine(settings)
    Base.metadata.create_all(engine)
    session_factory = get_session_factory(engine)
    with transaction.manager:
        dbsession = get_tm_session(session_factory, transaction.manager)
        dbsession.add(make_user("alice"))
        dbsession.add(make_user("bobby"))
        dbsession.add(make_user("newbie", set_up=False))
    return wsgi_app


@pytest.fixture
def testapp(app):
    return TestApp(app)


@pytest.fixture
def db(settings, app):
    """Run a callable inside a committed transaction against the test
    database - for seeding data that has no API (e.g. periodics)."""

    def run(fn):
        engine = get_engine(settings)
        session_factory = get_session_factory(engine)
        with transaction.manager:
            dbsession = get_tm_session(session_factory, transaction.manager)
            return fn(dbsession)

    return run


def csrf_token_from(response) -> str:
    return CSRF_RE.search(response.text).group(1)


def login(testapp, username: str = "alice", password: str = PASSWORD):
    """Log in (dropping any previous session) and return the CSRF token for
    follow-up requests."""
    testapp.reset()
    form_page = testapp.get("/login", status=200)
    token = csrf_token_from(form_page)
    testapp.post(
        "/login",
        {"username": username, "password": password, "csrf_token": token},
        status=302,
    )
    page = testapp.get("/invoices", status=200)
    return csrf_token_from(page)


def api_headers(token: str) -> dict:
    return {"X-CSRF-Token": token, "Accept": "application/json"}


@pytest.fixture
def client_payload():
    return {
        "entity": 0,
        "name": "ACME Corp",
        "street": "Industriestr.",
        "house_nr": "42",
        "zip_code": "54321",
        "city": "Hamburg",
        "country_id": "DE",
        "email": "billing@acme.example",
    }


def invoice_payload(client_id: int, **overrides) -> dict:
    today = date.today().isoformat()
    payload = {
        "client_id": client_id,
        "template_id": "3460dc0e",  # plain text template: no LaTeX required
        "vat_treatment": "standard",
        "date_issued": today,
        "date_service_start": today,
        "date_service_end": today,
        "amount": "100.00",
        "vat_perc": "19.00",
        "salutation": "Dear ::client_name::,",
        "body": "For services rendered.",
        "footer": "Please pay within a week.",
        "valediction": "Best",
        "signature": "::user_name-full::",
        "items": [],
    }
    payload.update(overrides)
    return payload
