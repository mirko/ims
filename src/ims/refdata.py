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
