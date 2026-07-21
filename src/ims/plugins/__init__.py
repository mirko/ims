"""Plugin registries.

gen1 collected plugins through a metaclass mount point and wildcard imports
(`from plugins import *`). gen2 keeps the pluggable shape but registers
explicitly: a plugin is an object with an `id`, added to one of the module
level registries below. Third-party plugins can register themselves in the
application factory.

Per-user availability: a plugin without a `users` attribute (or with
`users = None`) is available to everybody. To restrict it, set `users` to a
collection of user ids and/or usernames:

    class HouseTemplate:
        id = "ab12cd34"
        users = ["alice", 7]   # alice, and whoever has user id 7

Availability is enforced in three places: the reference-data listing (the
frontend only offers what the user may use), the API views (a request naming
an unavailable plugin id is rejected as unknown), and the issuing pipeline
itself (defence in depth, e.g. for periodics whose stored template was
restricted after the fact).
"""

from typing import Any

NUMBER_GENERATORS: dict[str, Any] = {}
INVOICE_TEMPLATES: dict[str, Any] = {}


class PluginError(Exception):
    """A template/renderer/generator failed; reported to the client as 412
    (kept from gen1's error contract)."""


def _register(registry: dict, plugin) -> None:
    if plugin.id in registry:
        raise ValueError(f"duplicate plugin id {plugin.id!r}")
    registry[plugin.id] = plugin


def register_number_generator(plugin) -> None:
    _register(NUMBER_GENERATORS, plugin)


def register_invoice_template(plugin) -> None:
    _register(INVOICE_TEMPLATES, plugin)


def is_available(plugin, user) -> bool:
    """True if the plugin has no `users` allowlist, or if it lists the
    user's id or username."""
    allowed = getattr(plugin, "users", None)
    if allowed is None:
        return True
    if user is None:
        return False
    return user.id in allowed or user.username in allowed


def available_to(registry: dict, user) -> list:
    """Plugins visible to a user (a User object, not an id)."""
    return [p for p in registry.values() if is_available(p, user)]


def load_builtin_plugins() -> None:
    if NUMBER_GENERATORS:  # already loaded
        return
    from . import number_generators
    from .invoice_templates import (
        html_din5008, html_nova, latex_gbrief2, latex_scrlttr2, simple_text,
    )

    register_number_generator(number_generators.YearPaddedSequence())
    register_number_generator(number_generators.YearBase64Fibonacci())
    register_number_generator(number_generators.YearPrimeSequence())
    register_invoice_template(latex_gbrief2.LatexGBrief2())
    register_invoice_template(latex_scrlttr2.LatexScrlttr2())
    register_invoice_template(html_din5008.HtmlDin5008())
    register_invoice_template(html_nova.HtmlNova())
    register_invoice_template(simple_text.SimpleText())
