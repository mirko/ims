from pathlib import Path

from jinja2 import Environment, FileSystemLoader, StrictUndefined
from jinja2 import TemplateError as JinjaTemplateError

from ... import PluginError
from .._context import formatted_context
from .._prose import TAGS_PLAIN, prose_markup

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
        # which VAT treatments this template can render correctly,
        # including their mandatory notices and tax-ID lines
        "vat_treatments": ["standard", "small_business", "exempt", "reverse_charge", "non_taxable_abroad"],
        # renders the per-rate breakdown required when items carry
        # different VAT rates (§ 14 Abs. 4 Nr. 7 UStG)
        "vat_breakdown_multi_rate": True,
        "salutation": True,
        "body": True,
        "items": {"pos": False, "desc": True, "amount": True, "vat": True},
        "multi_page": True,
        "cancellation": True,
        "footer": True,
        "reminders": True,
    }

    def render(self, ctx: dict) -> tuple[str, bytes]:
        # no escaping needed in plain text; formatting markers drop
        prepared = formatted_context(
            ctx, prose=lambda s: prose_markup(s, lambda x: x, TAGS_PLAIN)
        )
        try:
            source = _env.get_template("template.txt").render(**prepared)
        except JinjaTemplateError as exc:
            raise PluginError(f"Template rendering failed: {exc}") from exc
        return source, source.encode("utf-8")

    def render_reminder(self, ctx: dict) -> tuple[str, bytes]:
        # formatting markers drop in plain text, like invoice prose
        notice = dict(ctx["notice"])
        for key in ("salutation", "body", "valediction", "signature"):
            notice[key] = prose_markup(
                str(notice.get(key) or ""), lambda x: x, TAGS_PLAIN
            )
        try:
            source = _env.get_template("reminder.txt").render(
                **{**ctx, "notice": notice}
            )
        except JinjaTemplateError as exc:
            raise PluginError(f"Template rendering failed: {exc}") from exc
        return source, source.encode("utf-8")
