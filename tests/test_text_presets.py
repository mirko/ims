"""Text presets: named prose-default sets, the strongest layer of the
invoice-form prefill chain (preset > l10n baseline). Language-specific;
pure form-fill helpers - never stored on invoices."""

from .conftest import api_headers, login
from .test_settings import _current_settings


PRESET = {
    "name": "Mahnung freundlich",
    "language": "de",
    "strings": {
        "salutation": ["Sehr geehrte Damen und Herren,", "Lieber Herr ::client_name::,", "Liebe Frau ::client_name::,"],
        "footer": "Zahlbar sofort und ohne Abzug.",
    },
}


def test_preset_lifecycle(testapp):
    token = login(testapp)
    created = testapp.post_json(
        "/api/text-presets", PRESET, headers=api_headers(token), status=201
    ).json
    assert created["name"] == "Mahnung freundlich"
    assert created["strings"]["footer"] == "Zahlbar sofort und ohne Abzug."

    listing = testapp.get("/api/text-presets", status=200).json
    assert [p["id"] for p in listing] == [created["id"]]

    updated = testapp.put_json(
        f"/api/text-presets/{created['id']}",
        dict(PRESET, name="Mahnung bestimmt"),
        headers=api_headers(token), status=200,
    ).json
    assert updated["name"] == "Mahnung bestimmt"

    # duplicate name rejected
    testapp.post_json(
        "/api/text-presets", dict(PRESET, name="Mahnung bestimmt"),
        headers=api_headers(token), status=422,
    )

    testapp.delete(f"/api/text-presets/{created['id']}", headers=api_headers(token), status=204)
    assert testapp.get("/api/text-presets", status=200).json == []


def test_preset_validation(testapp):
    token = login(testapp)
    bad_language = dict(PRESET, language="klingon")
    assert "language" in testapp.post_json(
        "/api/text-presets", bad_language, headers=api_headers(token), status=422
    ).json["errors"]

    bad_key = dict(PRESET, strings={"betreff": "nope"})
    assert "strings" in testapp.post_json(
        "/api/text-presets", bad_key, headers=api_headers(token), status=422
    ).json["errors"]

    # subject IS a valid prose field (reminder letters print it) and
    # round-trips as a plain string
    with_subject = dict(
        PRESET, name="Mit Betreff", strings={"subject": "2. Mahnung"}
    )
    created = testapp.post_json(
        "/api/text-presets", with_subject, headers=api_headers(token), status=201
    ).json
    assert created["strings"]["subject"] == "2. Mahnung"

    # gendered fields must be variant lists, not plain strings
    bad_shape = dict(PRESET, strings={"salutation": "Hallo,"})
    assert "strings" in testapp.post_json(
        "/api/text-presets", bad_shape, headers=api_headers(token), status=422
    ).json["errors"]


def test_preset_ownership_isolation(testapp):
    token = login(testapp)
    pid = testapp.post_json(
        "/api/text-presets", PRESET, headers=api_headers(token), status=201
    ).json["id"]

    other = login(testapp, "bobby")
    assert testapp.get("/api/text-presets", status=200).json == []
    testapp.put_json(f"/api/text-presets/{pid}", PRESET, headers=api_headers(other), status=404)
    testapp.delete(f"/api/text-presets/{pid}", headers=api_headers(other), status=404)


def test_deleting_default_preset_clears_reference(testapp):
    token = login(testapp)
    pid = testapp.post_json(
        "/api/text-presets", PRESET, headers=api_headers(token), status=201
    ).json["id"]

    body = _current_settings(testapp)
    body["defaults"] = dict(body.get("defaults") or {}, text_preset_id=pid)
    user = testapp.put_json("/api/user", body, headers=api_headers(token), status=200).json
    assert user["defaults"]["text_preset_id"] == pid

    testapp.delete(f"/api/text-presets/{pid}", headers=api_headers(token), status=204)
    assert "text_preset_id" not in (
        testapp.get("/api/user", status=200).json["defaults"] or {}
    )


def test_refdata_carries_prose_defaults(testapp):
    login(testapp)  # alice: locale_invoices de_DE
    from ims.l10n import prose_defaults
    prose = testapp.get("/api/refdata", status=200).json["prose_defaults"]
    # wording is free: the API must serve exactly the catalog (de_DE user)
    assert prose == prose_defaults("de_DE")
    assert isinstance(prose["salutation"], list) and len(prose["salutation"]) == 3


def test_refdata_prose_defaults_by_language(testapp):
    login(testapp)
    from ims.l10n import prose_defaults
    by_lang = testapp.get("/api/refdata", status=200).json["prose_defaults_by_language"]
    assert set(by_lang) >= {"de", "en"}
    assert by_lang["en"] == prose_defaults("en")


def test_single_element_gendered_lists_act_as_generic(testapp):
    """Gendering stays a capability of the data structure, but the UI
    currently genders only the salutation - body/valediction arrive as
    single-element lists and consumers fall back to variant [0]."""
    token = login(testapp)
    preset = dict(PRESET, name="Generic body", strings={
        "salutation": ["Hallo,"],
        "body": ["Wir berechnen wie folgt:"],
        "valediction": ["Beste Grüße"],
    })
    created = testapp.post_json(
        "/api/text-presets", preset, headers=api_headers(token), status=201
    ).json
    assert created["strings"]["body"] == ["Wir berechnen wie folgt:"]
    assert created["strings"]["valediction"] == ["Beste Grüße"]


def test_preset_explicit_null_deselects_a_field(testapp):
    """strings[field] = null is the third state: the preset DESELECTS the
    field (vs absent = fall through to the baseline)."""
    token = login(testapp)
    created = testapp.post_json(
        "/api/text-presets",
        {"name": "Ohne Fuß", "language": "de",
         "strings": {"footer": None, "salutation": ["Hallo,"]}},
        headers=api_headers(token), status=201,
    ).json
    assert created["strings"]["footer"] is None
    assert created["strings"]["salutation"] == ["Hallo,"]


def test_text_preset_internal_comment(testapp):
    """The internal note is catalog metadata - a column, deliberately NOT
    a strings key (strings holds document text): stored, dumped, and the
    strings allow-list still rejects it as a prose field."""
    token = login(testapp)
    created = testapp.post_json(
        "/api/text-presets",
        dict(PRESET, comment="fuer Bestandskunden mit Skonto"),
        headers=api_headers(token), status=201,
    ).json
    assert created["comment"] == "fuer Bestandskunden mit Skonto"

    # inside strings it stays an unknown prose field
    bad = dict(PRESET, name="Anders", strings={"comment": "nope"})
    assert "strings" in testapp.post_json(
        "/api/text-presets", bad, headers=api_headers(token), status=422
    ).json["errors"]
