"""Localized strings for rendered documents.

Everything language-specific that appears on an invoice (mandatory VAT
notices, tax-identifier labels, the due-date line) lives in JSON catalogs
under data/l10n/<language>.json - not in Python code. Adding a language
means adding a catalog file; no code changes, no `if language == "de"`
branches anywhere.

Lookup falls back along the chain full locale -> language -> English
("de_AT" -> "de" -> "en"), so regional catalogs may override selectively.
Entries are str.format() patterns (e.g. "Tax number: {value}") so word
order is up to the translation, not the code.
"""

import json
from functools import lru_cache
from importlib.resources import files

DEFAULT_LANGUAGE = "en"


@lru_cache(maxsize=None)
def _catalog(ident: str) -> dict | None:
    resource = files("ims.data").joinpath("l10n").joinpath(f"{ident}.json")
    try:
        return json.loads(resource.read_text(encoding="utf-8"))
    except (FileNotFoundError, OSError):
        return None


def document_string(key: str, locale, default: str = "") -> str:
    """The catalog entry for `key` in the given locale (a Babel Locale or
    an identifier string), following the fallback chain."""
    ident = str(locale)
    language = ident.replace("-", "_").split("_")[0]
    chain = [ident]
    if language != ident:
        chain.append(language)
    if DEFAULT_LANGUAGE not in chain:
        chain.append(DEFAULT_LANGUAGE)
    for candidate in chain:
        catalog = _catalog(candidate)
        if catalog is not None and key in catalog:
            return catalog[key]
    return default


@lru_cache(maxsize=None)
def _ui_catalog_file(language: str) -> dict | None:
    resource = files("ims.data").joinpath("l10n").joinpath("ui").joinpath(
        f"{language}.json"
    )
    try:
        return json.loads(resource.read_text(encoding="utf-8"))
    except (FileNotFoundError, OSError):
        return None


def ui_languages() -> list[str]:
    """Languages the INTERFACE is translated into (ui/*.json)."""
    folder = files("ims.data").joinpath("l10n").joinpath("ui")
    return sorted(
        entry.name.removesuffix(".json")
        for entry in folder.iterdir()
        if entry.name.endswith(".json")
    )


@lru_cache(maxsize=None)
def ui_catalog(locale) -> dict:
    """The complete UI string catalog for `locale`: English as the base,
    overlaid with the locale's language catalog (missing keys therefore
    fall back to English per key, like document_string's chain). UI
    strings are deliberately SEPARATE from the document catalogs - they
    are product wording, not document wording."""
    language = str(locale).replace("-", "_").split("_")[0]
    merged = dict(_ui_catalog_file(DEFAULT_LANGUAGE) or {})
    if language != DEFAULT_LANGUAGE:
        merged.update(_ui_catalog_file(language) or {})
    return merged


def ui_string(key: str, locale) -> str:
    """One UI string (tests use this to stay wording-free)."""
    return ui_catalog(locale).get(key, key)


def prose_defaults(locale) -> dict:
    """The shipped baseline prose defaults for `locale`: the weakest layer
    of the prefill chain (text preset > these). Gendered fields hold
    [organisation, Mr., Mrs.] variants; consumers pick by client entity."""
    defaults = {
        field: document_string(f"prose_default.{field}", locale, default="")
        for field in ("salutation", "body", "body_lump_sum", "footer",
                      "valediction", "payment_terms", "payment_terms_no_due",
                      "signature", "reminder_body", "reminder_body_no_due")
    }
    # the default reminder NAME (= printed subject/escalation label) rides
    # along so the composer can prefill it in the document language
    defaults["reminder_name"] = document_string(
        "doc_label.reminder", locale, default="Payment reminder"
    )
    return defaults


def catalog_languages() -> list[str]:
    """Identifiers of the shipped catalog files (["de", "en", ...])."""
    directory = files("ims.data").joinpath("l10n")
    return sorted(
        entry.name[:-5] for entry in directory.iterdir()
        if entry.name.endswith(".json")
    )
