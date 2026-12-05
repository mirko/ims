"""Outbound e-mail: send an issued invoice to its client over SMTP.

This is the ONLY server-side outbound connection in IMS and it is OFF
until a user configures SMTP (host + encryption). Everything here works
on an explicit config object, never global state, so the settings page
can test a config the user is still editing (before it is saved).

Encryption modes mirror the mail world: "ssltls" opens an implicit-TLS
socket (SMTPS, usually :465), "starttls" upgrades a plain connection
(usually :587, but :25 is valid too - we key off the MODE, never the
port), "none" is cleartext. The password is stored/transported in the
clear because SMTP AUTH needs it (see DECISIONS.md 2026-07-22).
"""

import smtplib
import ssl
from dataclasses import dataclass
from email.message import EmailMessage
from email.utils import formataddr

from ..plugins import INVOICE_TEMPLATES

_TIMEOUT = 20  # seconds - a wedged SMTP server must not hang a request


class EmailError(Exception):
    """A user-fixable mail problem (bad config, auth, unreachable host),
    surfaced as a clean message; never leaks a stack trace to the UI."""


@dataclass
class SmtpConfig:
    host: str
    port: int
    encryption: str  # "none" | "starttls" | "ssltls"
    username: str | None = None
    password: str | None = None

    @property
    def configured(self) -> bool:
        return bool(self.host and self.encryption)


def config_from_user(user) -> SmtpConfig:
    return SmtpConfig(
        host=user.smtp_host or "",
        port=user.smtp_port or 0,
        encryption=user.smtp_encryption or "",
        username=user.smtp_username or None,
        password=user.smtp_password or None,
    )


def _connect(cfg: SmtpConfig) -> smtplib.SMTP:
    """Open and authenticate an SMTP connection per the config. The caller
    owns the returned object (quit() it). Translates the pile of
    smtplib/ssl/socket exceptions into one EmailError."""
    if not cfg.configured:
        raise EmailError("SMTP is not configured")
    try:
        if cfg.encryption == "ssltls":
            server = smtplib.SMTP_SSL(
                cfg.host, cfg.port, timeout=_TIMEOUT,
                context=ssl.create_default_context(),
            )
        else:
            server = smtplib.SMTP(cfg.host, cfg.port, timeout=_TIMEOUT)
            if cfg.encryption == "starttls":
                server.starttls(context=ssl.create_default_context())
        if cfg.username:
            server.login(cfg.username, cfg.password or "")
        return server
    except smtplib.SMTPAuthenticationError as exc:
        raise EmailError("authentication failed - check username/password") from exc
    except (ssl.SSLError, smtplib.SMTPNotSupportedError) as exc:
        raise EmailError(f"TLS/encryption error: {exc}") from exc
    except (OSError, smtplib.SMTPException) as exc:
        # SMTPConnectError, timeouts, DNS/refused, protocol errors
        raise EmailError(f"could not connect to the mail server: {exc}") from exc


def test_connection(cfg: SmtpConfig) -> None:
    """Connect (and authenticate, if credentials are set) then hang up.
    Raises EmailError on any failure; returns None on success."""
    server = _connect(cfg)
    try:
        server.noop()
    finally:
        try:
            server.quit()
        except smtplib.SMTPException:
            pass


def _sender(user) -> str:
    if not user.email:
        raise EmailError("set your own e-mail address in the profile first")
    return formataddr((user.name_full or user.username, user.email))


def _send(cfg: SmtpConfig, user, msg: EmailMessage) -> None:
    server = _connect(cfg)
    try:
        server.send_message(msg)
    except (OSError, smtplib.SMTPException) as exc:
        raise EmailError(f"the mail server rejected the message: {exc}") from exc
    finally:
        try:
            server.quit()
        except smtplib.SMTPException:
            pass


# what an invoice e-mail can carry: the issued document (for e-invoices
# the hybrid PDF) and - e-invoices only - the bare XRechnung XML
ATTACHMENTS = ("document", "xml")


def build_invoice_email(user, invoice, to: str, subject: str, body: str,
                        attachments=ATTACHMENTS) -> EmailMessage:
    """The MIME message: plain-text body plus the chosen `attachments` -
    "document" (the issued document; for e-invoices the hybrid PDF) and
    "xml" (the bare XRechnung XML, attached only for e-invoices). Same
    parts the download menu offers; both by default."""
    msg = EmailMessage()
    msg["From"] = _sender(user)
    msg["To"] = to
    msg["Subject"] = subject
    if user.email:
        msg["Reply-To"] = user.email
    # keep a records copy for the user, unless the invoice is already
    # going to them (no point Bcc'ing yourself a mail addressed to you)
    if getattr(user, "smtp_bcc_self", False) and user.email and user.email != to:
        msg["Bcc"] = user.email
    msg.set_content(body or "")

    if "document" in attachments:
        template = INVOICE_TEMPLATES.get(invoice.template_id)
        mime = getattr(template, "output_mime", "application/pdf") or "application/pdf"
        maintype, _, subtype = mime.partition("/")
        is_pdf = invoice.final and invoice.final.startswith(b"%PDF")
        ext = ".pdf" if is_pdf else (".txt" if maintype == "text" else ".bin")
        if is_pdf:
            maintype, subtype = "application", "pdf"
        msg.add_attachment(
            invoice.final or b"",
            maintype=maintype, subtype=subtype or "octet-stream",
            filename=f"{invoice.number}{ext}",
        )
    # e-invoices: the naked XRechnung (some B2G recipients want it
    # separately; the hybrid PDF already embeds the same XML)
    if "xml" in attachments and invoice.einvoice:
        msg.add_attachment(
            invoice.einvoice,
            maintype="application", subtype="xml",
            filename=f"{invoice.number}-xrechnung.xml",
        )
    return msg


def send_invoice_email(cfg: SmtpConfig, user, invoice, to, subject, body,
                       attachments=ATTACHMENTS) -> None:
    _send(cfg, user, build_invoice_email(user, invoice, to, subject, body,
                                         attachments))


def _email_replacements(user, client, invoice) -> dict:
    # the invoice-prose placeholders (names, date_due, amount_desc,
    # service_period) plus the invoice number - see issuing
    from .issuing import placeholder_values

    repl = dict(placeholder_values(invoice, user, client))
    repl["::invoice_number::"] = invoice.number or ""
    return repl


def invoice_email_draft(user, client, invoice) -> dict:
    """The editable draft the send dialog pre-fills: recipient (the
    client's e-mail), subject and body. Source precedence: the client's
    per-client override, else the built-in default in the USER's invoice
    locale (document_string falls back full-locale -> language ->
    English, so no country/language table is maintained; a client who
    needs another language gets a per-client override). ::placeholder::
    values are substituted here, once - the user edits the resolved
    text."""
    from .. import l10n

    locale = user.locale_invoices or "en"
    subject = client.email_subject or l10n.document_string("email.subject", locale)
    body = client.email_body or l10n.document_string("email.body", locale)
    repl = _email_replacements(user, client, invoice)
    for key, value in repl.items():
        subject = subject.replace(key, value)
        body = body.replace(key, value)
    return {"to": client.email or "", "subject": subject, "body": body}


def send_test_email(cfg: SmtpConfig, user) -> None:
    """A minimal message to the user's own address - proves the whole
    path (connect, auth, send) end to end."""
    if not user.email:
        raise EmailError("set your own e-mail address in the profile first")
    msg = EmailMessage()
    msg["From"] = _sender(user)
    msg["To"] = user.email
    msg["Subject"] = "IMS SMTP test"
    msg.set_content(
        "This is a test message from IMS. If you received it, your SMTP "
        "settings work."
    )
    _send(cfg, user, msg)
