"""Prose inline formatting (_prose): **bold**, *italic*, ++underline++.

The converter contract: engine markup around ENGINE-ESCAPED text, all
other markdown dead, marker-free text byte-identical to a plain
escape() - re-rendering existing documents must not change them.
"""

from html import escape as escape_html

from ims.plugins.invoice_templates._prose import (
    TAGS_HTML,
    TAGS_LATEX,
    TAGS_PLAIN,
    prose_markup,
)
from ims.plugins.renderers import escape_latex


def html(s):
    return prose_markup(s, escape_html, TAGS_HTML)


def latex(s):
    return prose_markup(s, escape_latex, TAGS_LATEX)


def plain(s):
    return prose_markup(s, lambda x: x, TAGS_PLAIN)


def test_three_marks_per_engine():
    src = "**fett** und *kursiv* und ++unterstrichen++"
    assert html(src) == "<strong>fett</strong> und <em>kursiv</em> und <u>unterstrichen</u>"
    assert latex(src) == "\\textbf{fett} und \\emph{kursiv} und \\underline{unterstrichen}"
    assert plain(src) == "fett und kursiv und unterstrichen"
    # underscore emphasis is CommonMark too
    assert html("_kursiv_") == "<em>kursiv</em>"


def test_marker_free_text_is_byte_identical_to_escape():
    for s in ("", "plain text", "5 % & § <tag> ~x", "a\nb\n\nc",
              "Zahlbar bis 20.07.2026."):
        assert html(s) == escape_html(s)
        assert latex(s) == escape_latex(s)
        assert plain(s) == s


def test_text_inside_marks_stays_engine_escaped():
    assert html("**a<b>&**") == "<strong>a&lt;b&gt;&amp;</strong>"
    assert latex("**5 % & _x_**") == "\\textbf{" + escape_latex("5 % & ") + "\\emph{x}}"


def test_other_markdown_stays_dead():
    # zero preset: no headings, links, images, lists, raw HTML
    for s in ("# heading", "[link](http://x)", "![img](y)",
              "> quote", "- item", "<b>html</b>"):
        assert plain(s) == s
        assert html(s) == escape_html(s)


def test_backslash_escapes_and_malformed_markers():
    assert plain("\\*literal\\*") == "*literal*"
    assert plain("**unclosed") == "**unclosed"
    assert plain("++unclosed") == "++unclosed"
    assert plain("+single+") == "+single+"


def test_monospace_code_spans():
    src = "run `ims-initialize-db` first"
    assert html(src) == "run <code>ims-initialize-db</code> first"
    assert latex(src) == "run \\texttt{ims-initialize-db} first"
    assert plain(src) == "run ims-initialize-db first"
    # code content is LITERAL per CommonMark: no nested formatting, but
    # still engine-escaped
    assert html("`**raw** & <x>`") == "<code>**raw** &amp; &lt;x&gt;</code>"
    assert plain("`unclosed") == "`unclosed"


def test_nesting_and_newlines():
    assert latex("**b *i***") == "\\textbf{b \\emph{i}}"
    # break tokens route through the engine escape (LaTeX: forced break)
    assert latex("a\n**b**") == escape_latex("a\n") + "\\textbf{b}"


HTML_CENTER = ('<span style="display: inline-block; width: 100%; '
               'text-align: center">')
LATEX_CENTER = ("\\noindent\\parbox[t]{\\linewidth}{\\centering ",
                "}\\hskip 0pt minus \\linewidth\\hbox{}")


def test_sizes_per_engine():
    src = "[groß]{.large} normal [klein]{.small}"
    assert html(src) == ('<span style="font-size: 1.1em">groß</span> normal '
                         '<span style="font-size: 0.9em">klein</span>')
    assert latex(src) == "{\\large groß} normal {\\small klein}"
    assert plain(src) == "groß normal klein"
    # blanks inside the attribute block are Pandoc syntax too
    assert plain("[x]{ .small }") == "x"


def test_centered_line_per_engine():
    src = "davor\n->Mitte<-\ndanach"
    assert html(src) == f"davor\n{HTML_CENTER}Mitte</span>\ndanach"
    assert latex(src) == (escape_latex("davor\n") + LATEX_CENTER[0] + "Mitte"
                          + LATEX_CENTER[1] + escape_latex("\ndanach"))
    assert plain(src) == "davor\nMitte\ndanach"
    # blanks around the arrows belong to the line, not to its content
    assert plain("a\n  ->Mitte<-  \nb") == "a\nMitte\nb"
    assert html("->Mitte<-  ") == f"{HTML_CENTER}Mitte</span>"


def test_layout_marks_nest_with_everything_else():
    assert html("->[**Danke** & tschüss]{.large}<-") == (
        f'{HTML_CENTER}<span style="font-size: 1.1em"><strong>Danke</strong>'
        " &amp; tschüss</span></span>")
    assert latex("[[a]{.small} *b*]{.large}") == "{\\large {\\small a} \\emph{b}}"
    # emphasis never pairs across a span boundary
    assert plain("**a [b** c]{.small}") == "**a b** c"


def test_arrows_and_brackets_elsewhere_stay_text():
    for s in (
        "A -> B <-",          # not a whole line
        "x ->y<-",            # line does not start with the arrow
        "->y<- x",            # line does not end with the arrow
        "-><-", "->  <-",     # nothing to center
        "->a\nb<-",           # one line only
        "[b]{.huge}",         # only the two size classes
        "[c] and [d](x)",     # no attribute block / a link stays dead
        "[e]{.large",         # unterminated attribute block
        "\\[f]{.small}",      # escaped bracket
    ):
        assert html(s) == escape_html(s.replace("\\[", "[")), s
        assert latex(s) == escape_latex(s.replace("\\[", "[")), s
    # centering is a top-level line property, never inside a size span
    assert plain("[->x<-]{.large}") == "->x<-"
    assert plain("\\->x<-") == "->x<-"
