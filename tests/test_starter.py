"""Shipped example presets (data/starter/*.json): seeded for the first
user by ims-initialize-db, validated through the SAME marshmallow
schemas the API uses - the files can never drift from the contract."""

import json

from sqlalchemy import select

from ims.models import User
from ims.schemas import ItemPresetSchema, TextPresetSchema
from ims.scripts.initialize_db import STARTER_DIR, seed_examples

from .conftest import api_headers, login


def test_starter_files_pass_the_api_schemas():
    files = sorted(STARTER_DIR.glob("*.json"))
    assert {f.stem for f in files} == {"de", "en"}
    for path in files:
        data = json.loads(path.read_text(encoding="utf-8"))
        assert data.get("text_presets") and data.get("item_presets")
        for entry in data["text_presets"]:
            loaded = TextPresetSchema().load(entry)  # raises on drift
            assert loaded["language"] == path.stem
        for entry in data["item_presets"]:
            loaded = ItemPresetSchema().load(entry)
            assert loaded["language"] == path.stem


def test_seed_examples_creates_usable_presets(testapp, db):
    token = login(testapp)

    def seed(dbsession):
        user = dbsession.execute(
            select(User).where(User.username == "alice")
        ).scalar_one()
        return seed_examples(dbsession, user)

    count = db(seed)
    text = testapp.get("/api/text-presets", status=200).json
    items = testapp.get("/api/item-presets", status=200).json
    assert len(text) + len(items) == count
    # the reminder escalation examples carry printed subjects
    assert all(p["reminder"] and p["strings"].get("subject") for p in text)
    # every example explains itself via the internal note
    assert all(p["comment"] for p in text + items)
    # user isolation: the examples belong to alice only
    login(testapp, "bobby")
    assert testapp.get("/api/text-presets", status=200).json == []
