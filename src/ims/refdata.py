"""Static reference data (countries, currencies, VAT rates, locales).

Loaded lazily and cached — gen1 parsed these JSON files at module import
time as a side effect, which made the models module impossible to import
in isolation.
"""

import json
from functools import lru_cache
from importlib.resources import files

from babel import Locale, UnknownLocaleError
from babel.localedata import locale_identifiers


def _load(name: str):
    return json.loads(files("ims.data").joinpath(name).read_text(encoding="utf-8"))


@lru_cache(maxsize=1)
def countries() -> dict[str, dict]:
    data = _load("country-codes.json")
    return {
        e["ISO3166-1-Alpha-2"]: {
            "id": e["ISO3166-1-Alpha-2"],
            "name": e["name"],
            "name_fr": e["name_fr"],
            "currency": e["currency_alphabetic_code"] or None,
            "minor_unit": e["currency_minor_unit"],
        }
        for e in data
        if e["ISO3166-1-Alpha-2"]
    }


@lru_cache(maxsize=1)
def currencies() -> dict[str, dict]:
    data = _load("country-codes.json")
    result: dict[str, dict] = {}
    for e in data:
        code = e["currency_alphabetic_code"]
        if not code:
            continue
        entry = result.setdefault(
            code,
            {
                "id": code,
                "name": e["currency_name"],
                "minor_unit": e["currency_minor_unit"],
                "countries": [],
            },
        )
        if e["ISO3166-1-Alpha-2"]:
            entry["countries"].append(e["ISO3166-1-Alpha-2"])
    return result


@lru_cache(maxsize=1)
def vat_rates() -> dict[str, dict]:
    data = _load("vat-rates.json")
    result = {}
    for e in data["rates"]:
        rates = e["periods"][0]["rates"]
        # 'standard' rate first, so it becomes the default choice
        result[e["country_code"]] = {
            "id": e["country_code"],
            "name": e["name"],
            "rates": list(reversed(list(rates.values()))),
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


LANGS_INTERFACE = [
    {"id": "en-GB", "name": "English (GB)"},
    {"id": "en-US", "name": "English (US)"},
]


# VAT treatments. The *reason* VAT is absent decides which notice an
# invoice must carry (§ 14 Abs. 4 UStG), so it is an explicit enum on the
# invoice rather than derived from missing rates. One treatment per
# invoice; genuinely mixed supplies belong on separate invoices.
#
#   with_vat          VAT rates/amounts appear on the invoice
#   issuer            "regular" (VAT scheme configured), "small_business"
#                     (no VAT scheme, § 19 UStG or equivalent), or "any"
#   requires_vat_ids  both parties' VAT IDs must exist and be printed
#   notice            mandatory invoice wording, by language
VAT_TREATMENTS = {
    "standard": {
        "id": "standard",
        "name": "Standard (with VAT)",
        "with_vat": True,
        "issuer": "regular",
        "requires_vat_ids": False,
        "notice": {},
    },
    "small_business": {
        "id": "small_business",
        "name": "Small business - no VAT (§ 19 UStG)",
        "with_vat": False,
        "issuer": "small_business",
        "requires_vat_ids": False,
        "notice": {
            "de": "Gemäß § 19 UStG wird keine Umsatzsteuer berechnet.",
            "en": "No VAT charged pursuant to the small business scheme "
                  "(§ 19 UStG).",
        },
    },
    "exempt": {
        "id": "exempt",
        "name": "VAT-exempt supply (e.g. § 4 UStG)",
        "with_vat": False,
        "issuer": "regular",
        "requires_vat_ids": False,
        "notice": {
            "de": "Die Leistung ist umsatzsteuerfrei.",
            "en": "This supply is exempt from VAT.",
        },
    },
    "reverse_charge": {
        "id": "reverse_charge",
        "name": "Reverse charge (recipient owes the VAT)",
        "with_vat": False,
        "issuer": "any",
        "requires_vat_ids": True,
        "notice": {
            "de": "Steuerschuldnerschaft des Leistungsempfängers "
                  "(Reverse-Charge-Verfahren).",
            "en": "Reverse charge: VAT to be accounted for by the "
                  "recipient (Art. 196 of the EU VAT Directive).",
        },
    },
}


def vat_notice(treatment_id: str, language: str) -> str:
    """The mandatory notice for a treatment in the given language,
    falling back to English; empty for treatments without one."""
    notice = VAT_TREATMENTS[treatment_id]["notice"]
    return notice.get(language) or notice.get("en") or ""
