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


def test_static_urls_bust_caches_per_revision(testapp):
    """Static asset URLs carry version AND build revision: keyed on the
    version alone, a deploy without a version bump served fresh templates
    with day-old cached app.js (the July "Edit button missing" incident)."""
    import re
    from importlib.metadata import version

    from ims.buildinfo import revision

    from .conftest import login

    login(testapp)
    html = testapp.get("/invoices", status=200).text
    token = re.search(r'app\.js\?x=([^"&]+)', html).group(1)
    rev = revision()
    assert token == (f"{version('ims')}-{rev}" if rev else version("ims"))
