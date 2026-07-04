"""Plugin registries.

gen1 collected plugins through a metaclass mount point and wildcard imports
(`from plugins import *`). gen2 keeps the pluggable shape but registers
explicitly: a plugin is an object with an `id`, added to one of the module
level registries below. Third-party plugins can register themselves in the
application factory.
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


def available_to(registry: dict, userid) -> list:
    """Plugins visible to a user: everything without a `users` allowlist,
    plus whatever lists the user."""
    return [
        p
        for p in registry.values()
        if getattr(p, "users", None) is None or userid in p.users
    ]


def load_builtin_plugins() -> None:
    if NUMBER_GENERATORS:  # already loaded
        return
    from . import number_generators
    from .invoice_templates import latex_gbrief, simple_text

    register_number_generator(number_generators.YearPaddedSequence())
    register_number_generator(number_generators.YearBase64Fibonacci())
    register_invoice_template(latex_gbrief.LatexGBrief())
    register_invoice_template(simple_text.SimpleText())
