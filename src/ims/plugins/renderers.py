"""Document renderers.

The LaTeX renderer shells out to `latexmk` (or `pdflatex`) instead of using
the abandoned `tex` PyPI package gen1 depended on.
"""

import logging
import shutil
import subprocess
import tempfile
from pathlib import Path

from . import PluginError

log = logging.getLogger(__name__)

# LaTeX escaping table, ported from gen1
_LATEX_ESCAPE = {
    "$": r"\$",
    "%": r"\%",
    "&": r"\&",
    "#": r"\#",
    "_": r"\_",
    "{": r"\{",
    "}": r"\}",
    "[": "{[}",
    "]": "{]}",
    '"': "{''}",
    "\\": r"\textbackslash{}",
    "~": r"\textasciitilde{}",
    "<": r"\textless{}",
    ">": r"\textgreater{}",
    "^": r"\textasciicircum{}",
    "`": "{}`",  # avoid ?` and !` ligatures
    "\n": "~\\\\",
}


# babel language names, keyed by ISO language code - LaTeX-generic, not
# template-specific: any LaTeX template plugin maps its invoice locale to
# a class/babel option through this. Extend alongside new l10n catalogs.
# Names are babel's INI names: every shipped LaTeX template loads babel
# with provide=* (the ini mechanism), where babel >= 26 rejects the
# legacy "ngerman" and "german" selects babel-de.ini with the reformed
# (1996) hyphenation - see DEVELOPMENT.md / DECISIONS.md 2026-12-03.
LATEX_BABEL_LANGUAGES = {"de": "german", "en": "english"}


def latex_language(locale_ident: str | None, default: str = "english") -> str:
    """The babel language name for an invoice locale ("de_AT" -> "german")."""
    language = (locale_ident or "en").replace("-", "_").split("_")[0]
    return LATEX_BABEL_LANGUAGES.get(language, default)


def escape_latex(value: str) -> str:
    return "".join(_LATEX_ESCAPE.get(c, c) for c in value)


def latex_to_pdf(source: str, resource_dir: Path | None = None) -> bytes:
    """Compile LaTeX source to PDF in a scratch directory.

    `resource_dir` may hold class/style files the document needs.
    """
    with tempfile.TemporaryDirectory(prefix="ims-latex-") as tmp:
        tmpdir = Path(tmp)
        if resource_dir is not None:
            for res in resource_dir.glob("*.cls"):
                shutil.copy(res, tmpdir / res.name)
            for res in resource_dir.glob("*.sty"):
                shutil.copy(res, tmpdir / res.name)
        (tmpdir / "invoice.tex").write_text(source, encoding="utf-8")

        if shutil.which("latexmk"):
            cmds = [["latexmk", "-pdf", "-interaction=nonstopmode", "invoice.tex"]]
        elif shutil.which("pdflatex"):
            # run twice for stable references
            cmds = [
                ["pdflatex", "-interaction=nonstopmode", "invoice.tex"],
                ["pdflatex", "-interaction=nonstopmode", "invoice.tex"],
            ]
        else:
            raise PluginError(
                "No LaTeX toolchain found (install latexmk or pdflatex)"
            )

        for cmd in cmds:
            # capture BYTES: TeX logs are not guaranteed UTF-8 (T1/8-bit
            # "Missing character" warnings, locale-dependent latexmk
            # chatter) - text=True once turned a stray 0xfc in the log of
            # an otherwise fine compile into a UnicodeDecodeError 500
            proc = subprocess.run(
                cmd,
                cwd=tmpdir,
                capture_output=True,
                timeout=120,
            )
            if proc.returncode != 0:
                # FULL compiler conversation to the server log (stderr ->
                # uwsgi -> journald in production; templates are
                # operator-deployed, so the operator is who debugs them).
                # The response carries only the distilled error markers -
                # no filesystem paths or TeX internals to arbitrary
                # authenticated users. Decoded tolerantly: this is
                # diagnostic text, odd bytes surface as \xNN escapes.
                stdout = proc.stdout.decode("utf-8", "backslashreplace")
                output = stdout
                if proc.stderr:
                    output += "\n--- stderr ---\n" + proc.stderr.decode(
                        "utf-8", "backslashreplace"
                    )
                log.error("LaTeX compilation failed (%s):\n%s",
                          " ".join(cmd), output)
                markers = "\n".join(
                    line for line in stdout.splitlines()
                    if line.startswith("!")
                ) or "no error marker in the compiler output"
                raise PluginError(
                    "LaTeX compilation failed - full compiler output is in "
                    f"the server log.\n{markers}"
                )

        pdf = tmpdir / "invoice.pdf"
        if not pdf.exists():
            log.error("LaTeX run succeeded but produced no PDF (%s)", tmpdir)
            raise PluginError("LaTeX compilation produced no PDF")
        return pdf.read_bytes()


def html_to_pdf(source: str, pdf_variant: str | None = None) -> bytes:
    """Render an HTML document string to PDF via WeasyPrint (in-process,
    no browser). `pdf_variant` selects a conformance target, e.g.
    "pdf/a-3b" - the container property e-invoice embedding requires.

    WeasyPrint is an OPTIONAL dependency (`pip install ims[html]`; the
    OpenWrt package gates it behind IMS_RENDERER_HTML): imported lazily
    so installations without it still serve every other template."""
    try:
        import weasyprint
    except ImportError as exc:
        raise PluginError(
            "HTML rendering needs WeasyPrint, which is not installed "
            "(pip install ims[html], plus the pango/pangoft2 system "
            "libraries)"
        ) from exc
    try:
        return weasyprint.HTML(string=source).write_pdf(
            pdf_variant=pdf_variant
        )
    except Exception as exc:  # weasyprint has no single error base class
        log.error("HTML rendering failed: %s", exc)
        raise PluginError(f"HTML rendering failed: {exc}") from exc
