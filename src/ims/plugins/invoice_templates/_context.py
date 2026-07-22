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

TEXT_FIELDS = ("salutation", "body", "footer", "valediction", "payment_terms", "signature")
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
    "ku_id",
    "bank_name",
    "iban",
    "bic",
    "email",
    "www",
    "phone",
    "mobile",
)


def _money(value, loc):
    return format_decimal(value, format="#,##0.00", locale=loc)


def _perc(value, loc):
    return format_decimal(value, locale=loc)


# quantities and percentages share the plain decimal format; separate
# names because they are separate concepts in the render contract
_number = _perc


def _service_period(start, end, loc) -> str:
    """ONE string describing the service period - templates print it
    verbatim, no array/branching (simplified 2026-07-22; the length-2
    list shape made every template carry the same if/else). Rules:
    same day -> one date; full calendar year(s) -> bare year(s); full
    calendar month(s) -> month names; anything else the exact range
    "start - end". Exact dates use dd.MM.y, the same numeric format as
    every other date on the document (decision 2026-07-15); whole
    months/years stay NAMED ("Juni 2026", "2026") - period labels, not
    dates."""
    if start == end:
        return format_date(start, format="dd.MM.y", locale=loc)
    if (start.month, start.day) == (1, 1) and (end.month, end.day) == (12, 31):
        if start.year == end.year:
            return format_date(start, format="y", locale=loc)
        return "%s - %s" % (
            format_date(start, format="y", locale=loc),
            format_date(end, format="y", locale=loc),
        )
    if start.day == 1 and end.day == monthrange(end.year, end.month)[1]:
        if (start.year, start.month) == (end.year, end.month):
            return format_date(start, format="MMMM y", locale=loc)
        return "%s - %s" % (
            format_date(start, format="MMMM y", locale=loc),
            format_date(end, format="MMMM y", locale=loc),
        )
    return "%s - %s" % (
        format_date(start, format="dd.MM.y", locale=loc),
        format_date(end, format="dd.MM.y", locale=loc),
    )


def formatted_context(ctx: dict, escape=lambda s: s, prose=None) -> dict:
    """Deep-copy the raw render context and turn every value into a display
    string: dates and money formatted for the user's invoice locale, all
    free-text fields passed through `escape`. `prose` (default: plain
    `escape`) converts the six prose fields - it is where inline
    formatting (**bold**, *italic*, ++underline++) becomes engine
    markup, see _prose.prose_markup."""
    inv = deepcopy(ctx["invoice"])
    loc = Locale.parse(inv["user"]["locale_invoices"])

    issued = inv["date_issued"]
    if hasattr(issued, "date"):
        issued = issued.date()
    inv["date_issued"] = format_date(issued, format="dd.MM.y", locale=loc)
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

    if inv.get("item_headers"):
        # escape and complete: templates print captions positionally, so
        # every key exists (missing ones as empty string). The AMOUNT
        # caption is not user text (since 2026-07-16): the printed column
        # holds line totals in quantity mode and plain prices otherwise,
        # so its caption is the matching catalog label - the same word
        # regardless of what older stored data may still carry.
        inv["item_headers"] = {
            key: escape(inv["item_headers"].get(key, ""))
            for key in ("quantity", "desc")
        }
        inv["item_headers"]["amount"] = escape(l10n.document_string(
            "doc_label.column_sum" if inv["with_quantities"]
            else "doc_label.column_price", loc
        ))
    else:
        inv["item_headers"] = None

    for item in inv["line_items"]:
        item["desc"] = escape(item["desc"])
        item["amount"] = _money(item["amount"], loc)
        # locale-formatted count, None when quantities are unused; babel's
        # default pattern trims trailing zeros ("2.500" -> "2,5")
        if item.get("quantity") is not None:
            item["quantity"] = _number(item["quantity"], loc)
        if item.get("vat_abs") is not None:
            item["vat_abs"] = _money(item["vat_abs"], loc)
        if item.get("vat_perc") is not None:
            item["vat_perc"] = _perc(item["vat_perc"], loc)

    vat_added = l10n.document_string("doc_label.vat_added", loc)
    vat_excl = l10n.document_string("doc_label.vat_excluded_hint", loc)
    for group in groups:
        group["perc"] = _perc(group["perc"], loc)
        group["vat_abs"] = _money(group["vat_abs"], loc)
        group["vat_label"] = escape(vat_added.format(perc=group["perc"]))
        group["vat_excl_hint"] = escape(vat_excl.format(perc=group["perc"]))
    inv["vat_groups"] = groups

    inv["amount"] = _money(inv["amount"], loc)
    inv["amount_gross"] = _money(inv["amount_gross"], loc)
    inv["vat_label"] = ""
    inv["vat_excl_hint"] = ""
    if not inv["line_items"]:
        if inv["vat_perc"] is not None:
            inv["vat_perc"] = _perc(inv["vat_perc"], loc)
            inv["vat_label"] = escape(vat_added.format(perc=inv["vat_perc"]))
            inv["vat_excl_hint"] = escape(vat_excl.format(perc=inv["vat_perc"]))
        if inv["vat_abs"] is not None:
            inv["vat_abs"] = _money(inv["vat_abs"], loc)

    # generic document labels for language-neutral templates
    inv["labels"] = {
        key: escape(l10n.document_string(f"doc_label.{key}", loc))
        for key in ("invoice", "cancellation", "date", "draft", "total",
                    "service_period", "bank", "iban", "bic",
                    "invoice_number", "invoice_number_short")
    }

    # legally required statements: the VAT notice for the treatment and
    # the tax identifiers - localized (l10n catalogs, keyed by the invoice
    # locale) and escaped centrally. The identifiers stay structured
    # ({kind, label, value}) so templates control formatting and placement
    # rather than receiving pre-baked lines.
    # cancellations MUST reference the original (legally load-bearing:
    # § 31 Abs. 5 UStDV lets the reference import the original's
    # content). The reference rides in the cancellation LABEL, which
    # supports {number}/{date} of the original - templates print it in
    # their subject line.
    if inv.get("cancels"):
        inv["labels"]["cancellation"] = escape(
            l10n.document_string("doc_label.cancellation", loc).format(
                number=inv["cancels"]["number"],
                date=format_date(
                    inv["cancels"]["date_issued"], format="medium", locale=loc
                ),
            )
        )

    inv["vat_notice"] = escape(
        l10n.document_string(f"vat_notice.{inv['vat_treatment']}", loc)
    )
    # the two named tax-id slots: label is the SHORT, kind-generic wording
    # ("USt-IdNr.", "Steuernummer"); label_long the party-disambiguated
    # form ("USt-IdNr. des Leistenden/Leistungsempfängers") - and it only
    # EXISTS for VAT ids, i.e. in the reverse-charge pair context. There
    # is no long form of the other kinds, so a template reaching for
    # label_long outside that context fails loudly instead of silently
    # printing the short label.
    entry = inv.get("issuer_tax_id")
    if entry:
        entry["label"] = escape(
            l10n.document_string(f"tax_id_label.{entry['kind']}", loc)
        )
        if entry["kind"] == "vat_id":
            entry["label_long"] = escape(
                l10n.document_string("tax_id_label.issuer_vat_id", loc)
            )
        entry["value"] = escape(str(entry["value"]))
    entry = inv.get("customer_tax_id")
    if entry:
        entry["label"] = escape(l10n.document_string("tax_id_label.vat_id", loc))
        entry["label_long"] = escape(
            l10n.document_string("tax_id_label.customer_vat_id", loc)
        )
        entry["value"] = escape(str(entry["value"]))

    for field in TEXT_FIELDS:
        inv[field] = (prose or escape)(inv[field] or "")
    for party in ("user", "client"):
        for field in PARTY_FIELDS:
            if inv[party].get(field):
                inv[party][field] = escape(str(inv[party][field]))

    return {"invoice": inv}
