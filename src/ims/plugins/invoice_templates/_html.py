"""Shared scaffold for HTML template plugins (the _latex.py analog).

Every HTML plugin needs the same three things: a standard-delimiter
Jinja2 environment (HTML has no syntax collision with {{ }}/{% %}; the
LaTeX-safe \\VAR/\\BLOCK forms are LaTeX-specific), the context escaped
with html.escape - per the render contract templates receive
PRE-escaped values, so the environment runs WITHOUT autoescape (it
would double-escape) - and the WeasyPrint compile step behind the
module-level `html_to_pdf` seam that tests monkeypatch and the
conformance suite detects. Subclasses provide identity/features and
their resource directory."""

import sys
from html import escape as _html_escape
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, StrictUndefined
from jinja2 import TemplateError as JinjaTemplateError

from .. import PluginError
from ..renderers import html_to_pdf
from ._context import formatted_context
from ._prose import TAGS_HTML, prose_markup


def escape_html(value: str) -> str:
    return _html_escape(str(value), quote=True)


def _nl2br(value: str) -> str:
    """Prose fields carry newlines; the values are already escaped, so
    inserting markup here is safe."""
    return (value or "").replace("\n", "<br>\n")


def html_environment(resource_dir: Path) -> Environment:
    env = Environment(
        loader=FileSystemLoader(resource_dir),
        trim_blocks=True,
        lstrip_blocks=True,
        # the context arrives escaped (render contract); autoescape on
        # top of that would double-escape into visible entities
        autoescape=False,
        undefined=StrictUndefined,
    )
    env.filters["nl2br"] = _nl2br
    return env


class HtmlTemplateBase:
    """Render template.html from the plugin's own directory via
    WeasyPrint. Subclasses set `resource_dir` and the usual plugin
    identity attributes, and keep a module-level `html_to_pdf` import -
    tests monkeypatch that name (and the conformance suite detects HTML
    plugins by it), mirroring the latex_to_pdf seam."""

    output_mime = "application/pdf"
    resource_dir: Path

    def _compile(self, source: str, pdf_variant: str | None) -> bytes:
        module = sys.modules[type(self).__module__]
        compile_fn = getattr(module, "html_to_pdf", html_to_pdf)
        return compile_fn(source, pdf_variant=pdf_variant)

    def render(self, ctx: dict) -> tuple[str, bytes]:
        prepared = formatted_context(
            ctx, escape=escape_html,
            prose=lambda s: prose_markup(s, escape_html, TAGS_HTML),
        )
        inv = prepared["invoice"]
        # same gating as the LaTeX templates: previews (drafts) skip the
        # PDF/A-3 conformance work, issued e-invoices always carry it
        variant = "pdf/a-3b" if (inv["einvoice"] and not inv["draft"]) else None
        env = html_environment(self.resource_dir)
        try:
            source = env.get_template("template.html").render(**prepared)
        except JinjaTemplateError as exc:
            raise PluginError(f"Template rendering failed: {exc}") from exc
        return source, self._compile(source, variant)

    def render_reminder(self, ctx: dict) -> tuple[str, bytes]:
        """Payment-reminder letter (reminder.html in the plugin dir);
        only for plugins declaring features["reminders"]. The context
        arrives pre-substituted and unescaped - escape here like
        render()."""
        notice = dict(ctx["notice"])
        # heading lines stay plain; the prose fields get inline
        # formatting like invoice prose (same converter, same subset)
        for key in ("name", "re_line"):
            notice[key] = escape_html(str(notice.get(key) or ""))
        for key in ("salutation", "body", "valediction", "signature"):
            notice[key] = prose_markup(
                str(notice.get(key) or ""), escape_html, TAGS_HTML
            )
        notice["labels"] = {k: escape_html(v) for k, v in notice["labels"].items()}
        for party in ("user", "client"):
            notice[party] = {
                k: (escape_html(str(v)) if isinstance(v, str) else v)
                for k, v in notice[party].items()
            }
        env = html_environment(self.resource_dir)
        try:
            source = env.get_template("reminder.html").render(notice=notice)
        except JinjaTemplateError as exc:
            raise PluginError(f"Template rendering failed: {exc}") from exc
        return source, self._compile(source, None)
