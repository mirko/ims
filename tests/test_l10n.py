"""Document-string catalogs: language files under data/l10n/, looked up
with a full-locale -> language -> English fallback chain. No language
checks in code; adding a language means adding a catalog file."""

from babel import Locale

from ims import l10n


def test_language_catalog_is_used():
    assert (
        l10n.document_string("tax_id_label.tax_number", Locale.parse("de_DE"))
        == "Steuernummer"
    )
    value = l10n.document_string("prose_default.payment_terms", "de")
    # wording is free (product choice); the catalog must exist and carry
    # the placeholder the pipeline resolves
    assert "::date_due::" in value


def test_lump_sum_body_default_carries_amount_desc():
    """The lump-sum body baseline ties the printed supply description to
    the e-invoice line name (BT-153) via the ::amount_desc:: placeholder;
    both catalogs must carry it, and prose_defaults() must expose the
    variant so the form's prefill chain can pick it."""
    for lang in ("de", "en"):
        assert "::amount_desc::" in l10n.document_string(
            "prose_default.body_lump_sum", lang
        )
        assert "::amount_desc::" in l10n.prose_defaults(lang)["body_lump_sum"]


def test_unknown_language_falls_back_to_english():
    # an unknown language resolves to the English catalog entry - assert
    # equality with the English lookup, not a wording literal
    assert l10n.document_string(
        "tax_id_label.vat_id", Locale.parse("fr_FR")
    ) == l10n.document_string("tax_id_label.vat_id", "en")
    assert l10n.document_string(
        "vat_notice.exempt", "nl"
    ) == l10n.document_string("vat_notice.exempt", "en")
    # and it is genuinely the English one, not empty
    assert l10n.document_string("vat_notice.exempt", "en")


def test_regional_variant_falls_back_to_language():
    # no de_AT.json exists; de.json serves it - compare against the
    # catalog, not a wording literal (wording is a product choice)
    assert l10n.document_string(
        "vat_notice.small_business", Locale.parse("de_AT")
    ) == l10n.document_string("vat_notice.small_business", "de")
    assert l10n.document_string("vat_notice.small_business", "de")


def test_missing_key_yields_default():
    assert l10n.document_string("vat_notice.standard", "de") == ""
    assert l10n.document_string("no_such_key", "de", default="x") == "x"

def test_invoice_number_labels_present():
    """Full and abbreviated invoice-number labels ship for both languages
    (the abbreviation is free wording - § 14 Abs. 4 Nr. 4 mandates the
    number, not any caption)."""
    for lang in ("de", "en"):
        assert l10n.document_string("doc_label.invoice_number", lang)
        assert l10n.document_string("doc_label.invoice_number_short", lang)
    assert l10n.document_string("doc_label.invoice_number_short", "de") == "R-Nr."


def test_ui_catalogs_have_identical_keys():
    """en and de UI catalogs carry the same key set - a key added to one
    language only surfaces as its raw name in the other (t() falls back
    to the key)."""
    import json
    from pathlib import Path

    base = Path("src/ims/data/l10n/ui")
    en = set(json.loads((base / "en.json").read_text()))
    de = set(json.loads((base / "de.json").read_text()))
    assert en == de, f"only en: {sorted(en - de)}; only de: {sorted(de - en)}"
