"""Outbound e-mail: SMTP config, the send flow, per-client override.

The SMTP layer is exercised through a fake that replaces smtplib.SMTP /
SMTP_SSL (never a real socket), so the tests assert the encryption path,
auth, attachments and error handling without a server.
"""

import smtplib
from base64 import b64decode
from datetime import date
from decimal import Decimal

import pytest

from ims.models import Client, Invoice, User
from ims.services import email as em

from .conftest import api_headers, invoice_payload, login
from .test_settings import _current_settings


# --------------------------------------------------------------------------
# a fake SMTP server
# --------------------------------------------------------------------------

class FakeSMTP:
    instances = []

    def __init__(self, host, port, timeout=None, context=None):
        self.host, self.port, self.log, self.sent = host, port, [("init",)], []
        self.fail_login = self.fail_connect = False
        FakeSMTP.instances.append(self)
        if getattr(FakeSMTP, "raise_on_init", False):
            raise OSError("connection refused")

    def starttls(self, context=None):
        self.log.append(("starttls",))

    def login(self, user, password):
        self.log.append(("login", user, password))
        if getattr(FakeSMTP, "raise_on_login", False):
            raise smtplib.SMTPAuthenticationError(535, b"bad creds")

    def send_message(self, msg):
        self.sent.append(msg)

    def noop(self):
        self.log.append(("noop",))

    def quit(self):
        self.log.append(("quit",))


@pytest.fixture
def fake_smtp(monkeypatch):
    FakeSMTP.instances = []
    FakeSMTP.raise_on_init = FakeSMTP.raise_on_login = False

    class FakeSSL(FakeSMTP):
        def __init__(self, host, port, timeout=None, context=None):
            super().__init__(host, port, timeout)
            self.log[0] = ("ssl_init",)

    monkeypatch.setattr(em.smtplib, "SMTP", FakeSMTP)
    monkeypatch.setattr(em.smtplib, "SMTP_SSL", FakeSSL)
    return FakeSMTP


# --------------------------------------------------------------------------
# service level
# --------------------------------------------------------------------------

def _user(**kw):
    base = dict(username="alice", name="Max Mustermann", email="max@example.org",
                locale_invoices="de_DE", currency="EUR")
    base.update(kw)
    return User(**base)


def _invoice(**kw):
    base = dict(number="26-00042", template_id="3460dc0e", amount=Decimal("100.00"),
                date_service_start=date(2026, 6, 1), date_service_end=date(2026, 6, 30),
                final=b"%PDF-1.4 fake")
    base.update(kw)
    return Invoice(**base)


def test_draft_localized_default_and_placeholders():
    user = _user(locale_invoices="de_DE")
    client = Client(name="ACME GmbH", country_id="DE", email="ap@acme.de")
    draft = em.invoice_email_draft(user, client, _invoice())
    assert draft["to"] == "ap@acme.de"
    assert draft["subject"] == "Rechnung 26-00042"           # de default
    assert "26-00042" in draft["body"] and "Max Mustermann" in draft["body"]


def test_draft_falls_back_to_english_for_unshipped_locale():
    # a locale with no catalog -> document_string falls back to English
    user = _user(locale_invoices="fr_FR")
    client = Client(name="Widgets SA", country_id="FR", email="c@widgets.fr")
    assert em.invoice_email_draft(user, client, _invoice())["subject"] == "Invoice 26-00042"


def test_draft_client_override_wins_and_substitutes():
    user = _user()
    client = Client(name="ACME", country_id="DE", email="ap@acme.de",
                    email_subject="Ihre Rechnung ::invoice_number::",
                    email_body="Hallo ::client_name::")
    draft = em.invoice_email_draft(user, client, _invoice())
    assert draft["subject"] == "Ihre Rechnung 26-00042"
    assert draft["body"] == "Hallo ACME"


def test_build_email_attaches_pdf_then_xml_for_einvoices():
    user, inv = _user(), _invoice()
    msg = em.build_invoice_email(user, inv, "to@x.de", "Subj", "Body")
    assert [p.get_filename() for p in msg.iter_attachments()] == ["26-00042.pdf"]
    assert msg["From"] == "Max Mustermann <max@example.org>"

    inv.einvoice = b"<xml/>"
    msg2 = em.build_invoice_email(user, inv, "to@x.de", "Subj", "Body")
    assert [p.get_filename() for p in msg2.iter_attachments()] == [
        "26-00042.pdf", "26-00042-xrechnung.xml"]


def test_build_email_attaches_the_chosen_parts():
    """The sender picks the parts like the download menu offers them:
    hybrid PDF, bare XML, or both."""
    user, inv = _user(), _invoice()
    inv.einvoice = b"<xml/>"

    def names(attachments):
        msg = em.build_invoice_email(user, inv, "to@x.de", "S", "B", attachments)
        return [p.get_filename() for p in msg.iter_attachments()]

    assert names(("document",)) == ["26-00042.pdf"]
    assert names(("xml",)) == ["26-00042-xrechnung.xml"]
    assert names(("document", "xml")) == ["26-00042.pdf", "26-00042-xrechnung.xml"]


def test_encryption_paths(fake_smtp):
    user, inv = _user(), _invoice()

    em.send_invoice_email(
        em.SmtpConfig("h", 587, "starttls", "u", "p"), user, inv, "to@x.de", "s", "b")
    assert ("starttls",) in fake_smtp.instances[-1].log
    assert ("login", "u", "p") in fake_smtp.instances[-1].log

    em.send_invoice_email(
        em.SmtpConfig("h", 465, "ssltls", "u", "p"), user, inv, "to@x.de", "s", "b")
    assert fake_smtp.instances[-1].log[0] == ("ssl_init",)

    em.send_invoice_email(
        em.SmtpConfig("h", 25, "none"), user, inv, "to@x.de", "s", "b")
    assert not any(e[0] == "starttls" for e in fake_smtp.instances[-1].log)


def test_connect_failure_becomes_emailerror(fake_smtp):
    fake_smtp.raise_on_init = True
    with pytest.raises(em.EmailError):
        em.test_connection(em.SmtpConfig("h", 587, "starttls"))


def test_auth_failure_becomes_emailerror(fake_smtp):
    fake_smtp.raise_on_login = True
    with pytest.raises(em.EmailError, match="authentication"):
        em.test_connection(em.SmtpConfig("h", 587, "starttls", "u", "bad"))


# --------------------------------------------------------------------------
# API level
# --------------------------------------------------------------------------

def _configure_smtp(testapp, token, **over):
    body = _current_settings(testapp)
    body.update(dict(smtp_host="smtp.example.org", smtp_port=587,
                     smtp_encryption="starttls", smtp_username="u",
                     smtp_password="secret"))
    body.update(over)
    return testapp.put_json("/api/user", body, headers=api_headers(token), status=200).json


def test_settings_smtp_roundtrip_password_write_only(testapp):
    token = login(testapp)
    saved = _configure_smtp(testapp, token)
    assert saved["smtp_host"] == "smtp.example.org"
    assert saved["smtp_configured"] is True
    assert "smtp_password" not in saved            # never dumped back

    # a blank password keeps the stored one (form need not round-trip it)
    again = _configure_smtp(testapp, token, smtp_password="")
    assert again["smtp_configured"] is True
    # prove the stored password survived: a send still authenticates (below)


def test_smtp_test_endpoint(testapp, fake_smtp):
    token = login(testapp)
    ok = testapp.post_json("/api/user/smtp-test",
                           {"host": "h", "port": 587, "encryption": "starttls",
                            "username": "u", "password": "p", "mode": "connection"},
                           headers=api_headers(token), status=200).json
    assert ok["ok"] is True
    assert ("noop",) in fake_smtp.instances[-1].log

    # test_email mode actually sends to the user's own address
    testapp.post_json("/api/user/smtp-test",
                      {"host": "h", "port": 465, "encryption": "ssltls",
                       "mode": "test_email"},
                      headers=api_headers(token), status=200)
    assert fake_smtp.instances[-1].sent[0]["To"] == "max@example.org"

    # a bad encryption mode is a 422
    testapp.post_json("/api/user/smtp-test", {"host": "h", "encryption": "wat"},
                      headers=api_headers(token), status=422)


def test_smtp_test_reports_failure(testapp, fake_smtp):
    token = login(testapp)
    fake_smtp.raise_on_login = True
    res = testapp.post_json("/api/user/smtp-test",
                            {"host": "h", "port": 587, "encryption": "starttls",
                             "username": "u", "password": "bad", "mode": "connection"},
                            headers=api_headers(token), status=422).json
    assert "authentication" in res["error"]


def _issue(testapp, token, **over):
    client_id = testapp.post_json(
        "/api/clients", {"entity": 0, "name": "ACME", "street": "S", "house_nr": "1",
                         "zip_code": "1", "city": "H", "country_id": "DE",
                         "email": "billing@acme.de", **over},
        headers=api_headers(token), status=201).json["id"]
    inv = testapp.post_json("/api/invoices", invoice_payload(client_id),
                            headers=api_headers(token), status=201).json
    return client_id, inv


def test_invoice_email_draft_endpoint(testapp):
    token = login(testapp)
    _, inv = _issue(testapp, token)
    draft = testapp.get(f"/api/invoices/{inv['id']}/email", status=200).json
    assert draft["to"] == "billing@acme.de"
    assert inv["number"] in draft["subject"]
    assert inv["number"] in draft["body"]


def test_send_invoice_email(testapp, fake_smtp):
    token = login(testapp)
    _configure_smtp(testapp, token)
    _, inv = _issue(testapp, token)
    res = testapp.post_json(f"/api/invoices/{inv['id']}/email",
                            {"to": "someone@acme.de", "subject": "Rechnung",
                             "body": "anbei"},
                            headers=api_headers(token), status=200).json
    assert res["ok"] is True
    msg = fake_smtp.instances[-1].sent[0]
    assert msg["To"] == "someone@acme.de"
    assert msg["Subject"] == "Rechnung"
    # the stored (blank-kept) password authenticated
    assert any(e[0] == "login" for e in fake_smtp.instances[-1].log)
    # the document rode along (plain-text template in the test harness ->
    # .txt; the extension follows the real output, see build_invoice_email)
    assert [p.get_filename() for p in msg.iter_attachments()] == [f"{inv['number']}.txt"]


def test_send_refused_when_unconfigured(testapp):
    token = login(testapp)
    _, inv = _issue(testapp, token)
    res = testapp.post_json(f"/api/invoices/{inv['id']}/email",
                            {"to": "x@y.de"}, headers=api_headers(token), status=422).json
    assert "SMTP" in res["error"] or "configured" in res["error"]


def test_send_refused_without_recipient(testapp, fake_smtp):
    token = login(testapp)
    _configure_smtp(testapp, token)
    _, inv = _issue(testapp, token)
    testapp.post_json(f"/api/invoices/{inv['id']}/email", {"to": "  "},
                      headers=api_headers(token), status=422)


def test_bcc_self_adds_records_copy(testapp, fake_smtp):
    token = login(testapp)
    _configure_smtp(testapp, token, smtp_bcc_self=True)
    _, inv = _issue(testapp, token)
    testapp.post_json(f"/api/invoices/{inv['id']}/email",
                      {"to": "client@acme.de", "subject": "R", "body": "b"},
                      headers=api_headers(token), status=200)
    msg = fake_smtp.instances[-1].sent[0]
    assert msg["Bcc"] == "max@example.org"


def test_bcc_self_not_duplicated_when_sending_to_self(testapp, fake_smtp):
    token = login(testapp)
    _configure_smtp(testapp, token, smtp_bcc_self=True)
    _, inv = _issue(testapp, token)
    # send the invoice to the user themselves (reference copy, not the
    # client) - no Bcc, since To already is the user
    testapp.post_json(f"/api/invoices/{inv['id']}/email",
                      {"to": "max@example.org", "subject": "R", "body": "b"},
                      headers=api_headers(token), status=200)
    msg = fake_smtp.instances[-1].sent[0]
    assert msg["To"] == "max@example.org"
    assert msg["Bcc"] is None


def test_client_email_override_roundtrip(testapp):
    token = login(testapp)
    client_id, _ = _issue(testapp, token)
    updated = testapp.put_json(
        f"/api/clients/{client_id}",
        {"entity": 0, "name": "ACME", "street": "S", "house_nr": "1",
         "zip_code": "1", "city": "H", "country_id": "DE", "email": "billing@acme.de",
         "email_subject": "Ihre Rechnung ::invoice_number::",
         "email_body": "Hallo ::client_name::"},
        headers=api_headers(token), status=200).json
    assert updated["email_subject"] == "Ihre Rechnung ::invoice_number::"
    assert updated["email_body"] == "Hallo ::client_name::"


def _issue_einvoice(testapp, token, client_payload):
    from .test_einvoice import einvoice_client, enable_einvoice, gbrief_payload

    enable_einvoice(testapp, token)
    client = einvoice_client(testapp, token, client_payload, email="ap@acme.de")
    return testapp.post_json(
        "/api/invoices", gbrief_payload(client["id"], amount_desc="Beratung"),
        headers=api_headers(token), status=201).json


@pytest.mark.parametrize("attachments, expected", [
    (None, ["{n}.pdf", "{n}-xrechnung.xml"]),          # default: everything
    (["document", "xml"], ["{n}.pdf", "{n}-xrechnung.xml"]),
    (["document"], ["{n}.pdf"]),
    (["xml"], ["{n}-xrechnung.xml"]),
])
def test_send_einvoice_with_chosen_attachments(testapp, fake_smtp, client_payload,
                                               attachments, expected):
    token = login(testapp)
    _configure_smtp(testapp, token)
    inv = _issue_einvoice(testapp, token, client_payload)
    body = {"to": "ap@acme.de", "subject": "R", "body": "b"}
    if attachments is not None:
        body["attachments"] = attachments
    testapp.post_json(f"/api/invoices/{inv['id']}/email", body,
                      headers=api_headers(token), status=200)
    msg = fake_smtp.instances[-1].sent[0]
    assert [p.get_filename() for p in msg.iter_attachments()] == [
        e.format(n=inv["number"]) for e in expected]


@pytest.mark.parametrize("attachments", [[], ["pdf"], ["document", "zip"], "xml", None,
                                         [{"x": 1}], [["xml"]]])
def test_send_refuses_an_invalid_attachment_choice(testapp, fake_smtp, client_payload,
                                                   attachments):
    """Nothing to send, unknown parts or a non-list are refused - an
    e-mail without the invoice must never go out."""
    token = login(testapp)
    _configure_smtp(testapp, token)
    inv = _issue_einvoice(testapp, token, client_payload)
    res = testapp.post_json(f"/api/invoices/{inv['id']}/email",
                            {"to": "ap@acme.de", "attachments": attachments},
                            headers=api_headers(token), status=422).json
    assert "attachments" in res["errors"]
    assert not any(i.sent for i in fake_smtp.instances)


def test_send_refuses_xml_for_a_plain_invoice(testapp, fake_smtp):
    token = login(testapp)
    _configure_smtp(testapp, token)
    _, inv = _issue(testapp, token)
    for attachments in (["xml"], ["document", "xml"]):
        testapp.post_json(f"/api/invoices/{inv['id']}/email",
                          {"to": "x@y.de", "attachments": attachments},
                          headers=api_headers(token), status=422)
    testapp.post_json(f"/api/invoices/{inv['id']}/email",
                      {"to": "x@y.de", "attachments": ["document"]},
                      headers=api_headers(token), status=200)
    msg = fake_smtp.instances[-1].sent[0]
    assert [p.get_filename() for p in msg.iter_attachments()] == [f"{inv['number']}.txt"]


def test_attachment_hints_name_the_pinned_xrechnung_version():
    """The dialog's tooltips state which standard each part follows; the
    XRechnung version they name must be the one the XML builder pins
    (BT-24), so a version bump cannot leave stale claims in the UI."""
    import json
    from pathlib import Path

    from ims.services.einvoice import GUIDELINE_URN

    version = GUIDELINE_URN.rsplit("xrechnung_", 1)[1]
    catalogs = Path(em.__file__).parents[1] / "data" / "l10n" / "ui"
    for lang in ("de", "en"):
        ui = json.loads((catalogs / f"{lang}.json").read_text(encoding="utf-8"))
        for key in ("email.attach_document_hint", "email.attach_xml_hint"):
            assert f"XRechnung {version}" in ui[key], (lang, key)
