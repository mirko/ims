"""Smoke test: every HTML page renders for a logged-in user. Catches
template/view wiring slips (e.g. a page view not supplying the layout's
bootstrap payload) that API- and browser-flow tests never touch."""

import pytest

from .conftest import login

PAGES = (
    "/dashboard",
    "/invoices",
    "/invoices/new",
    "/text-presets",
    "/item-presets",
    "/periodics",
    "/clients",
    "/clients/new",
    "/settings",
)


@pytest.mark.parametrize("path", PAGES)
def test_page_renders(testapp, path):
    login(testapp)
    res = testapp.get(path, status=200)
    assert "text/html" in res.content_type
