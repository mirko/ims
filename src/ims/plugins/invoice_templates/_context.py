"""Locale-aware formatting of the render context.

gen1 called `locale.setlocale()` per request to format money and dates,
which mutates process-global state and is not thread safe (a known issue,
see gen1's braindump.txt). Babel formats against explicit locale objects
instead.
"""

from calendar import monthrange
from copy import deepcopy

from babel import Locale
from babel.dates import format_date
from babel.numbers import format_decimal

from ... import l10n

TEXT_FIELDS = ("salutation", "body", "footer", "valediction", "signature")
PARTY_FIELDS = (
    "name",
    "name_first",
    "name_full",
    "street",
    "house_nr",
    "zip_code",
    "city",
    "vat_id",
    "tax_number",
)


def _tax_lines(inv: dict, loc) -> list[str]:
    """The party tax identifiers the invoice must state, as display lines.
    Every invoice carries the issuer's VAT ID or tax number (§ 14 Abs. 4
    Nr. 2 UStG); reverse charge additionally names both parties' VAT IDs.
    All wording comes from the l10n catalogs for the invoice locale."""

    def line(key: str, value: str) -> str:
        return l10n.document_string(key, loc).format(value=value)

    lines = []
    if inv["vat_treatment"] == "reverse_charge":
        lines.append(line("tax_line.supplier_vat_id", inv["user"]["vat_id"]))
        lines.append(line("tax_line.customer_vat_id", inv["client"]["vat_id"]))
    elif inv["user"].get("vat_id"):
        lines.append(line("tax_line.vat_id", inv["user"]["vat_id"]))
    elif inv["user"].get("tax_number"):
        lines.append(line("tax_line.tax_number", inv["user"]["tax_number"]))
    return [entry for entry in lines if entry]


def _money(value, loc):
    return format_decimal(value, format="#,##0.00", locale=loc)


def _perc(value, loc):
    return format_decimal(value, locale=loc)


def _service_period(start, end, loc) -> list[str]:
    """One or two strings describing the service period (rules from gen1):
    same day -> one date; full calendar months -> month names; else the
    exact date range."""
    if start == end:
        return [format_date(start, format="dd.MM.y", locale=loc)]
    if start.day == 1 and end.day == monthrange(end.year, end.month)[1]:
        if (start.year, start.month) == (end.year, end.month):
            return [format_date(start, format="MMMM y", locale=loc)]
        return [
            format_date(start, format="MMMM y", locale=loc),
            format_date(end, format="MMMM y", locale=loc),
        ]
    return [
        format_date(start, format="dd.MM.y", locale=loc),
        format_date(end, format="dd.MM.y", locale=loc),
    ]


def formatted_context(ctx: dict, escape=lambda s: s) -> dict:
    """Deep-copy the raw render context and turn every value into a display
    string: dates and money formatted for the user's invoice locale, all
    free-text fields passed through `escape`."""
    inv = deepcopy(ctx["invoice"])
    loc = Locale.parse(inv["user"]["locale_invoices"])

    issued = inv["date_issued"]
    if hasattr(issued, "date"):
        issued = issued.date()
    inv["date_issued"] = format_date(issued, format="d. MMMM y", locale=loc)
    inv["date_service"] = _service_period(
        inv["date_service_start"], inv["date_service_end"], loc
    )

    # group items by VAT rate first (needs the raw Decimal percentages)
    groups = []
    if inv["line_items"] and not inv["no_vat"]:
        for perc in sorted({i["vat_perc"] for i in inv["line_items"] if i["vat_perc"]}):
            groups.append(
                {
                    "perc": perc,
                    "vat_abs": inv["vat_abs"][perc],
                    "lines": [i for i in inv["line_items"] if i["vat_perc"] == perc],
                }
            )

    for item in inv["line_items"]:
        item["desc"] = escape(item["desc"])
        item["amount"] = _money(item["amount"], loc)
        if item.get("vat_abs") is not None:
            item["vat_abs"] = _money(item["vat_abs"], loc)
        if item.get("vat_perc") is not None:
            item["vat_perc"] = _perc(item["vat_perc"], loc)

    for group in groups:
        group["perc"] = _perc(group["perc"], loc)
        group["vat_abs"] = _money(group["vat_abs"], loc)
    inv["vat_groups"] = groups

    inv["amount"] = _money(inv["amount"], loc)
    inv["amount_gross"] = _money(inv["amount_gross"], loc)
    if not inv["line_items"]:
        if inv["vat_perc"] is not None:
            inv["vat_perc"] = _perc(inv["vat_perc"], loc)
        if inv["vat_abs"] is not None:
            inv["vat_abs"] = _money(inv["vat_abs"], loc)

    # Zahlungsziel as a ready display line; cancellations have no due date
    if inv.get("date_due"):
        due = format_date(inv["date_due"], format="dd.MM.y", locale=loc)
        pattern = l10n.document_string("payment_due", loc)
        inv["payment_due_line"] = escape(pattern.format(date=due)) if pattern else ""
    else:
        inv["payment_due_line"] = ""

    # legally required statements: the VAT notice for the treatment and
    # the tax identifier lines - localized (l10n catalogs, keyed by the
    # invoice locale) and escaped centrally, so templates only have to
    # print them (and their features declare that they do)
    inv["vat_notice"] = escape(
        l10n.document_string(f"vat_notice.{inv['vat_treatment']}", loc)
    )
    inv["tax_lines"] = [escape(line) for line in _tax_lines(inv, loc)]

    for field in TEXT_FIELDS:
        inv[field] = escape(inv[field] or "")
    for party in ("user", "client"):
        for field in PARTY_FIELDS:
            if inv[party].get(field):
                inv[party][field] = escape(str(inv[party][field]))

    return {"invoice": inv}
