"""Static reference data (countries, currencies, VAT rates, units,
locales).

Loaded lazily and cached — gen1 parsed these files at module import
time as a side effect, which made the models module impossible to import
in isolation. Every vendored file is a VERBATIM copy of its public
source; provenance, licenses and refresh procedure: data/SOURCES.md.
"""

import csv
import json
from datetime import date
from functools import lru_cache
from importlib.resources import files

from babel import Locale, UnknownLocaleError
from babel.localedata import locale_identifiers


def _load(name: str):
    return json.loads(files("ims.data").joinpath(name).read_text(encoding="utf-8"))


def _load_rows(name: str) -> list[dict]:
    text = files("ims.data").joinpath(name).read_text(encoding="utf-8")
    return list(csv.DictReader(text.splitlines()))


@lru_cache(maxsize=1)
def countries() -> dict[str, dict]:
    """datasets/country-codes (ODC-PDDL); multi-currency territories list
    codes comma-joined - the FIRST one is the customary unit."""
    result = {}
    for e in _load_rows("country-codes.csv"):
        code = e["ISO3166-1-Alpha-2"]
        if not code:
            continue
        currency = (e["ISO4217-currency_alphabetic_code"] or "").split(",")[0]
        minor = (e["ISO4217-currency_minor_unit"] or "").split(",")[0]
        result[code] = {
            "id": code,
            "name": e["CLDR display name"] or e["official_name_en"] or code,
            "name_fr": e["official_name_fr"],
            "currency": currency or None,
            "minor_unit": int(minor) if minor.strip().isdigit() else None,
        }
    return result


@lru_cache(maxsize=1)
def currencies() -> dict[str, dict]:
    result: dict[str, dict] = {}
    for e in _load_rows("country-codes.csv"):
        codes = (e["ISO4217-currency_alphabetic_code"] or "").split(",")
        names = (e["ISO4217-currency_name"] or "").split(",")
        minors = (e["ISO4217-currency_minor_unit"] or "").split(",")
        for i, code in enumerate(c.strip() for c in codes if c.strip()):
            minor = minors[i].strip() if i < len(minors) else ""
            entry = result.setdefault(
                code,
                {
                    "id": code,
                    "name": names[i].strip() if i < len(names) else code,
                    "minor_unit": int(minor) if minor.isdigit() else None,
                    "countries": [],
                },
            )
            if e["ISO3166-1-Alpha-2"]:
                entry["countries"].append(e["ISO3166-1-Alpha-2"])
    return result


@lru_cache(maxsize=1)
def units() -> dict[str, dict]:
    """UN/ECE Recommendation N°20 units of measure (EN 16931's BT-130
    code list), mirrored verbatim from KoSIT's XRepository
    (urn:xoev-de:kosit:codeliste:rec20_3) - the exact list the XRechnung
    validator enforces. Refresh procedure: DEVELOPMENT.md."""
    data = _load("unit-codes.json")
    return {
        code: {"id": code, "name": name} for code, name in data["daten"]
    }


@lru_cache(maxsize=1)
def vat_rates() -> dict[str, dict]:
    """ibericode/vat-rates (MIT): {items: {CC: [periods, newest first]}}.
    The effective period is picked ONCE per process (lru_cache) - a rate
    change coming into force needs a restart to appear, which is fine
    for a picker: the invoice's own VAT rate is always user-chosen."""
    data = _load("vat-rates.json")
    today = date.today().isoformat()
    result = {}
    for cc, periods in data["items"].items():
        current = next(
            (p for p in periods if p["effective_from"] <= today), periods[-1]
        )
        rates = current["rates"]
        result[cc] = {
            "id": cc,
            "name": countries().get(cc, {"name": cc})["name"],
            # 'standard' rate first, so it becomes the default choice
            "rates": [rates["standard"]]
            + [v for k, v in rates.items() if k != "standard"],
        }
    return result


@lru_cache(maxsize=1)
def locales() -> list[dict]:
    """Locales usable for invoice formatting (via Babel; gen1 exposed the
    process-global, thread-unsafe C locale database instead)."""
    return [{"id": ident} for ident in sorted(locale_identifiers())]


def parse_locale(ident: str) -> Locale | None:
    try:
        return Locale.parse(ident)
    except (ValueError, UnknownLocaleError):
        return None


# VAT treatments - see VAT.md, the single point of truth for the legal
# basis, flag semantics, enforcement and rendering contract. Update it
# with any change here.
#
# The *reason* VAT is absent decides which notice an
# invoice must carry (§ 14 Abs. 4 UStG), so it is an explicit enum on the
# invoice rather than derived from missing rates. One treatment per
# invoice; genuinely mixed supplies belong on separate invoices.
#
# The mandatory notice wording is language-specific and therefore NOT
# defined here: it lives in the l10n catalogs (data/l10n/<language>.json)
# under the keys "vat_notice.<treatment id>".
#
#   with_vat          VAT rates/amounts appear on the invoice
#   issuer            "regular" (VAT scheme configured), "small_business"
#                     (no VAT scheme, § 19 UStG or equivalent), or "any"
#   requires_vat_ids  both parties' VAT IDs must exist and be printed
VAT_TREATMENTS = {
    "standard": {
        "id": "standard",
        "name": "Standard (with VAT)",
        "with_vat": True,
        "issuer": "regular",
        "requires_vat_ids": False,
    },
    "small_business": {
        "id": "small_business",
        "name": "Small business - no VAT (§ 19 UStG)",
        "with_vat": False,
        "issuer": "small_business",
        "requires_vat_ids": False,
    },
    "exempt": {
        "id": "exempt",
        "name": "VAT-exempt supply (e.g. § 4 UStG)",
        "with_vat": False,
        "issuer": "regular",
        "requires_vat_ids": False,
    },
    "non_taxable_abroad": {
        "id": "non_taxable_abroad",
        # place of supply abroad (§ 3a UStG): NOT taxable in Germany -
        # a different legal category than "exempt" (§ 4: taxable but
        # freed); different notice, different Voranmeldung line
        "name": "Not taxable in Germany (place of supply abroad)",
        "with_vat": False,
        # small-business issuers too: place-of-supply rules apply to them
        # equally, and the § 19 notice would be inapposite abroad
        "issuer": "any",
        "requires_vat_ids": False,
    },
    "reverse_charge": {
        "id": "reverse_charge",
        "name": "Reverse charge (recipient owes the VAT)",
        "with_vat": False,
        "issuer": "any",
        "requires_vat_ids": True,
    },
}
