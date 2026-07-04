from pathlib import Path

from jinja2 import Environment, FileSystemLoader, StrictUndefined
from jinja2 import TemplateError as JinjaTemplateError

from ... import PluginError
from .._context import formatted_context

HERE = Path(__file__).parent

_env = Environment(
    loader=FileSystemLoader(HERE),
    trim_blocks=True,
    autoescape=False,
    undefined=StrictUndefined,
)


class SimpleText:
    id = "3460dc0e"
    version = "0.2"
    name = "Plain text (example)"
    desc = (
        "Minimal plain-text invoice; mainly a reference for writing "
        "template plugins."
    )
    output_mime = "text/plain"
    features = {
        "preview": True,
        "vat": True,
        "no_vat": True,
        "salutation": True,
        "body": True,
        "items": {"pos": True, "desc": True, "amount": True, "vat": True},
        "multi_page": True,
        "cancellation": True,
        "footer": True,
    }

    def render(self, ctx: dict) -> tuple[str, bytes]:
        prepared = formatted_context(ctx)  # no escaping needed in plain text
        try:
            source = _env.get_template("template.txt").render(**prepared)
        except JinjaTemplateError as exc:
            raise PluginError(f"Template rendering failed: {exc}") from exc
        return source, source.encode("utf-8")
