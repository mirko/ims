"""Per-user plugin availability: a plugin with a `users` allowlist (user ids
and/or usernames) is invisible and unusable for everyone else."""

import pytest

from ims.plugins import INVOICE_TEMPLATES, NUMBER_GENERATORS, load_builtin_plugins
from ims.plugins.invoice_templates.simple_text import SimpleText
from ims.plugins.number_generators import YearPaddedSequence

from .conftest import api_headers, invoice_payload, login


class _AliceOnlyTemplate(SimpleText):
    id = "t-alice1"
    name = "Alice's house template"
    users = ["alice"]  # by username


class _BobOnlyGenerator(YearPaddedSequence):
    id = "g-bob001"
    name = "Bob's numbering"
    users = [2]  # by user id (bob is created second in conftest)


@pytest.fixture
def restricted_plugins():
    load_builtin_plugins()
    template, generator = _AliceOnlyTemplate(), _BobOnlyGenerator()
    INVOICE_TEMPLATES[template.id] = template
    NUMBER_GENERATORS[generator.id] = generator
    yield
    del INVOICE_TEMPLATES[template.id]
    del NUMBER_GENERATORS[generator.id]


def _create_client(testapp, token, payload):
    return testapp.post_json(
        "/api/clients", payload, headers=api_headers(token), status=201
    ).json["id"]


def test_refdata_hides_restricted_plugins(testapp, restricted_plugins):
    login(testapp, "alice")
    refdata = testapp.get("/api/refdata", status=200).json
    assert any(t["id"] == "t-alice1" for t in refdata["invoice_templates"])
    assert not any(g["id"] == "g-bob001" for g in refdata["number_generators"])

    login(testapp, "bobby")
    refdata = testapp.get("/api/refdata", status=200).json
    assert not any(t["id"] == "t-alice1" for t in refdata["invoice_templates"])
    assert any(g["id"] == "g-bob001" for g in refdata["number_generators"])


def test_restricted_template_usable_by_listed_user(
    testapp, restricted_plugins, client_payload
):
    token = login(testapp, "alice")
    client_id = _create_client(testapp, token, client_payload)
    created = testapp.post_json(
        "/api/invoices",
        invoice_payload(client_id, template_id="t-alice1"),
        headers=api_headers(token),
        status=201,
    ).json
    assert created["template"]["id"] == "t-alice1"


def test_restricted_template_rejected_for_others(
    testapp, restricted_plugins, client_payload
):
    token = login(testapp, "bobby")
    client_id = _create_client(testapp, token, client_payload)
    for path in ("/api/invoices", "/api/invoices/preview"):
        res = testapp.post_json(
            path,
            invoice_payload(client_id, template_id="t-alice1"),
            headers=api_headers(token),
            status=422,
        ).json
        # reported as unknown, not as forbidden: existence is not leaked
        assert res["errors"]["template_id"] == ["unknown template"]


def test_restricted_generator_in_settings(testapp, restricted_plugins):
    from .test_settings import _current_settings

    # bob is listed (by id) and may select the generator
    token = login(testapp, "bobby")
    body = _current_settings(testapp)
    body["invoice_nr_generator_id"] = "g-bob001"
    updated = testapp.put_json(
        "/api/user", body, headers=api_headers(token), status=200
    ).json
    assert updated["invoice_nr_generator_id"] == "g-bob001"

    # alice is not
    token = login(testapp, "alice")
    body = _current_settings(testapp)
    body["invoice_nr_generator_id"] = "g-bob001"
    res = testapp.put_json(
        "/api/user", body, headers=api_headers(token), status=422
    ).json
    assert "invoice_nr_generator_id" in res["errors"]


def test_issuing_blocks_stale_restricted_references(
    testapp, restricted_plugins, client_payload
):
    """Defence in depth: alice issues with her template, then the allowlist
    changes - the next attempt fails cleanly with 412 from the pipeline
    (view-level check reports 422 first, so simulate by narrowing the list
    between check and use is not possible via HTTP; instead verify the
    service check directly)."""
    from ims.plugins import PluginError
    from ims.services import issuing
    from ims.models import Client, Invoice, User

    user = User(id=99, username="mallory", password_hash="x")
    for field in User.SETUP_FIELDS:
        if getattr(user, field, None) is None:
            setattr(user, field, "x")
    user.invoice_nr_generator_id = "e4a7e4c8"
    user.tax_number = "x"  # set_up also requires a tax identifier now
    invoice = Invoice(template_id="t-alice1")
    with pytest.raises(PluginError, match="unknown or not available"):
        issuing.issue(None, user, Client(name="c"), invoice)
