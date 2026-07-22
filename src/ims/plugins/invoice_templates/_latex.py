"""Shared scaffold for LaTeX template plugins.

Every LaTeX plugin needs the same three things: a Jinja2 environment
with LaTeX-safe delimiters (\\VAR{...}, \\BLOCK{...} - so template syntax
cannot collide with LaTeX markup; replaces gen1's Cheetah), the escaped
render context with the babel language attached, and the compile step.
Subclasses provide identity/features and their resource directory."""

from pathlib import Path

from jinja2 import Environment, FileSystemLoader, StrictUndefined
from jinja2 import TemplateError as JinjaTemplateError

from .. import PluginError
from ..renderers import escape_latex, latex_language, latex_to_pdf
from ._context import formatted_context
from ._prose import TAGS_LATEX, prose_markup


def latex_environment(resource_dir: Path) -> Environment:
    return Environment(
        loader=FileSystemLoader(resource_dir),
        block_start_string=r"\BLOCK{",
        block_end_string="}",
        variable_start_string=r"\VAR{",
        variable_end_string="}",
        comment_start_string=r"\COMMENT{",
        comment_end_string="}",
        trim_blocks=True,
        autoescape=False,
        undefined=StrictUndefined,
    )


class LatexTemplateBase:
    """Render template.tex from the plugin's own directory and compile it.

    Subclasses set `resource_dir` (their package directory, also the
    source of .cls/.sty files for the compile step) and the usual plugin
    identity attributes."""

    output_mime = "application/pdf"
    resource_dir: Path

    def render(self, ctx: dict) -> tuple[str, bytes]:
        prepared = formatted_context(
            ctx, escape=escape_latex,
            prose=lambda s: prose_markup(s, escape_latex, TAGS_LATEX),
        )
        prepared["invoice"]["latex_language"] = latex_language(
            ctx["invoice"]["user"]["locale_invoices"]
        )
        env = latex_environment(self.resource_dir)
        try:
            source = env.get_template("template.tex").render(**prepared)
        except JinjaTemplateError as exc:
            raise PluginError(f"Template rendering failed: {exc}") from exc
        # the compile step resolves through the PLUGIN's module namespace:
        # tests monkeypatch `<plugin module>.latex_to_pdf` (and the
        # conformance suite detects LaTeX plugins by that attribute)
        import sys

        module = sys.modules[type(self).__module__]
        compile_fn = getattr(module, "latex_to_pdf", latex_to_pdf)
        return source, compile_fn(source, resource_dir=self.resource_dir)

    def render_reminder(self, ctx: dict) -> tuple[str, bytes]:
        """Payment-reminder letter (reminder.tex in the plugin dir); only
        for plugins declaring features["reminders"]. The context arrives
        pre-substituted and unescaped - escape here like render()."""
        import sys

        notice = dict(ctx["notice"])
        # heading lines stay plain; the prose fields get inline
        # formatting like invoice prose (same converter, same subset)
        for key in ("name", "re_line"):
            notice[key] = escape_latex(str(notice.get(key) or ""))
        for key in ("salutation", "body", "valediction", "signature"):
            notice[key] = prose_markup(
                str(notice.get(key) or ""), escape_latex, TAGS_LATEX
            )
        notice["labels"] = {k: escape_latex(v) for k, v in notice["labels"].items()}
        for party in ("user", "client"):
            notice[party] = {
                k: (escape_latex(str(v)) if isinstance(v, str) else v)
                for k, v in notice[party].items()
            }
        notice["latex_language"] = latex_language(
            ctx["notice"]["user"]["locale_invoices"]
        )
        env = latex_environment(self.resource_dir)
        try:
            source = env.get_template("reminder.tex").render(notice=notice)
        except JinjaTemplateError as exc:
            raise PluginError(f"Template rendering failed: {exc}") from exc
        module = sys.modules[type(self).__module__]
        compile_fn = getattr(module, "latex_to_pdf", latex_to_pdf)
        return source, compile_fn(source, resource_dir=self.resource_dir)
