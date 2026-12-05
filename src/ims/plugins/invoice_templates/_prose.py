"""Inline formatting for prose: **bold**, *italic*, ++underline++, `mono`,
[bigger]{.large}, [smaller]{.small} and ->a centered line<-.

A CommonMark inline SUBSET via markdown-it-py (the reference CommonMark
implementation for Python), parsed on the "zero" preset with only
emphasis, backslash-escapes, newlines and inline code enabled. Links,
images, headings and raw HTML never parse - prose stays prose, a stray
'#' or '[' means nothing. Inline code (`monospace`) keeps its content
LITERAL per CommonMark - no nested formatting, no backslash escapes.

Size and centering have no CommonMark syntax; they use the established
extensions: Pandoc's bracketed spans restricted to the classes .large
and .small, and the markdown-it-center-text arrows for whole lines
(_layout_plugin below). Both nest with every other mark, e.g.
->[**Thank you**]{.large}<-.

++underline++ is the markdown-it ecosystem's established ins syntax
(underline does not exist in core Markdown). The Python plugin
collection (mdit-py-plugins) does not ship that plugin, so _ins_plugin
below is a faithful port of the official markdown-it-ins rule -
structurally identical to markdown-it-py's own built-in strikethrough
rule (~~), which is the same double-marker pattern with a different
character.

The converter walks the inline token stream and emits per-engine markup
(TAGS_*), passing every text segment through the engine's existing
escape function: the injection contract (LaTeX specials, HTML entities)
holds by construction - only OUR generated wrappers surround the
escaped text. Text without any markers round-trips byte-identically to
a plain escape() (pinned by tests): re-rendering existing documents
does not change them.

Known, accepted edge (see DECISIONS.md 2026-07-22): placeholder values
substituted into prose at issue time (::client_name:: ...) are parsed
like any other prose - a client literally named "*stars*" would
italicize. CommonMark backslash-escapes (\\*) render the character
literally if that ever needs working around.
"""

import re

from markdown_it import MarkdownIt
from markdown_it.rules_inline.state_inline import Delimiter, StateInline


def _ins_tokenize(state: StateInline, silent: bool) -> bool:
    start = state.pos
    ch = state.src[start]
    if silent or ch != "+":
        return False
    scanned = state.scanDelims(state.pos, True)
    length = scanned.length
    if length < 2:
        return False
    if length % 2:
        token = state.push("text", "", 0)
        token.content = ch
        length -= 1
    i = 0
    while i < length:
        token = state.push("text", "", 0)
        token.content = ch + ch
        state.delimiters.append(
            Delimiter(
                marker=ord(ch),
                length=0,  # disable "rule of 3" length checks
                token=len(state.tokens) - 1,
                end=-1,
                open=scanned.can_open,
                close=scanned.can_close,
            )
        )
        i += 2
    state.pos += scanned.length
    return True


def _ins_post(state: StateInline, delimiters: list[Delimiter]) -> None:
    lone_markers = []
    for start_delim in delimiters:
        if start_delim.marker != 0x2B or start_delim.end == -1:  # '+'
            continue
        end_delim = delimiters[start_delim.end]

        token = state.tokens[start_delim.token]
        token.type = "ins_open"
        token.tag = "ins"
        token.nesting = 1
        token.markup = "++"
        token.content = ""

        token = state.tokens[end_delim.token]
        token.type = "ins_close"
        token.tag = "ins"
        token.nesting = -1
        token.markup = "++"
        token.content = ""

        if (
            state.tokens[end_delim.token - 1].type == "text"
            and state.tokens[end_delim.token - 1].content == "+"
        ):
            lone_markers.append(end_delim.token - 1)

    # odd runs split as `+` + `++`...: move the stray marker behind the
    # closing tags it ended up in front of (mirrors strikethrough)
    while lone_markers:
        i = lone_markers.pop()
        j = i + 1
        while j < len(state.tokens) and state.tokens[j].type == "ins_close":
            j += 1
        j -= 1
        if i != j:
            state.tokens[i], state.tokens[j] = state.tokens[j], state.tokens[i]


def _ins_post_process(state: StateInline) -> None:
    _ins_post(state, state.delimiters)
    for meta in state.tokens_meta:
        if meta and "delimiters" in meta:
            _ins_post(state, meta["delimiters"])


def _ins_plugin(md: MarkdownIt) -> None:
    md.inline.ruler.before("emphasis", "ins", _ins_tokenize)
    md.inline.ruler2.before("emphasis", "ins", _ins_post_process)


def _wrap(state: StateInline, kind: str, start: int, end: int, after: int) -> None:
    """Emit kind_open, the inline-parsed src[start:end], kind_close and
    continue at `after` - the nesting mechanism of markdown-it's own
    link rule. Tokens with nesting +1/-1 open/close their own delimiter
    scope, so emphasis cannot pair across the wrapper's boundary."""
    old_max = state.posMax
    state.pos, state.posMax = start, end
    state.push(kind + "_open", "", 1)
    state.md.inline.tokenize(state)
    state.push(kind + "_close", "", -1)
    state.pos, state.posMax = after, old_max


# [text]{.large} / [text]{.small}: Pandoc's bracketed-span syntax,
# restricted to the two size classes. Anything else after the closing
# bracket (no attribute block, another class, a link target) leaves the
# brackets literal - a stray '[' still means nothing.
_SPAN_ATTRS = re.compile(r"\{ *\.(large|small) *\}")


def _span_tokenize(state: StateInline, silent: bool) -> bool:
    if state.src[state.pos] != "[":
        return False
    label_end = state.md.helpers.parseLinkLabel(state, state.pos)
    if label_end < 0:
        return False
    attrs = _SPAN_ATTRS.match(state.src, label_end + 1, state.posMax)
    if attrs is None:
        return False
    if silent:
        state.pos = attrs.end()
    else:
        _wrap(state, attrs.group(1), state.pos + 1, label_end, attrs.end())
    return True


# ->a centered line<-: the markdown-it-center-text convention. Centering
# is a property of a whole line, so the markers must open the line
# (leading blanks allowed) and close it (trailing blanks allowed), at
# top level only (not inside a size span). An arrow anywhere else is
# text ("A -> B" stays as typed).
def _center_tokenize(state: StateInline, silent: bool) -> bool:
    src, pos = state.src, state.pos
    if state.level or not src.startswith("->", pos):
        return False
    line_start = src.rfind("\n", 0, pos) + 1
    if src[line_start:pos].strip():
        return False
    line_end = src.find("\n", pos, state.posMax)
    if line_end < 0:
        line_end = state.posMax
    content_end = len(src[:line_end].rstrip()) - 2
    if content_end <= pos + 2 or not src.startswith("<-", content_end):
        return False
    if not src[pos + 2:content_end].strip():
        return False
    # trailing blanks belong to the centered line (consumed with it)
    if silent:
        state.pos = line_end
    else:
        _wrap(state, "center", pos + 2, content_end, line_end)
    return True


def _layout_plugin(md: MarkdownIt) -> None:
    md.inline.ruler.before("emphasis", "prose_center", _center_tokenize)
    md.inline.ruler.before("emphasis", "prose_span", _span_tokenize)


_md = (
    MarkdownIt("zero")
    .enable(["emphasis", "escape", "newline", "backticks"])
    .enable(["balance_pairs", "fragments_join"], ignoreInvalid=True)
    .use(_ins_plugin)
    .use(_layout_plugin)
)

# Sizes: LaTeX's \large/\small at the templates' 11pt base are 12pt and
# 10pt (+9.6 %, -8.7 %); the HTML ratios match them. A centered line
# keeps its line breaks from the surrounding prose: it is a full-width
# box INSIDE the running text (HTML inline-block, LaTeX top-aligned
# \parbox), so it sits between the neighbouring lines exactly like any
# other line - no paragraph break, no extra spacing, and no \par token
# (letter-class macros such as g-brief2's \Anrede take non-\long
# arguments, where \par is an error). A paragraph's last line may
# reserve free space (scrlttr2's parskip=half: 1em of \parfillskip),
# which would push a full \linewidth box past the margin; the shrinkable
# glue after the box absorbs it (finite - infinite shrink is a TeX
# error in paragraphs), and the empty \hbox keeps TeX from discarding
# that glue at the paragraph end. The box keeps its natural width
# (\rlap would not): scrlttr2's \closing sizes itself by measuring
# the closing text. "Centered"
# means within the area the template gives the field - g-brief2 sets
# its closing in a 3.5in box, so a centered closing centers there.
TAGS_HTML = {
    "strong": ("<strong>", "</strong>"),
    "em": ("<em>", "</em>"),
    "ins": ("<u>", "</u>"),
    "code": ("<code>", "</code>"),
    "large": ('<span style="font-size: 1.1em">', "</span>"),
    "small": ('<span style="font-size: 0.9em">', "</span>"),
    "center": (
        '<span style="display: inline-block; width: 100%; text-align: center">',
        "</span>",
    ),
}
# \underline is core LaTeX (no extra package); note it does not wrap
# across lines - fine for the short phrases prose emphasis is for
TAGS_LATEX = {
    "strong": ("\\textbf{", "}"),
    "em": ("\\emph{", "}"),
    "ins": ("\\underline{", "}"),
    "code": ("\\texttt{", "}"),
    "large": ("{\\large ", "}"),
    "small": ("{\\small ", "}"),
    "center": (
        "\\noindent\\parbox[t]{\\linewidth}{\\centering ",
        "}\\hskip 0pt minus \\linewidth\\hbox{}",
    ),
}
# plain text drops the markers ("**word**" prints as "word")
TAGS_PLAIN = {
    kind: ("", "")
    for kind in ("strong", "em", "ins", "code", "large", "small", "center")
}

_OPEN_CLOSE = {
    f"{kind}_{edge}": (kind, i)
    for kind in ("strong", "em", "ins", "large", "small", "center")
    for i, edge in enumerate(("open", "close"))
}


def prose_markup(text, escape, tags) -> str:
    """Convert prose markdown to engine markup; `escape` is the engine's
    text escape (identity for plain text), `tags` one of TAGS_*."""
    if not text:
        return escape(text or "")
    out = []
    for block in _md.parseInline(text):
        for tok in block.children or ():
            kind = _OPEN_CLOSE.get(tok.type)
            if kind is not None:
                out.append(tags[kind[0]][kind[1]])
            elif tok.type == "code_inline":
                # literal content per CommonMark, engine-escaped as text
                out.append(tags["code"][0] + escape(tok.content) + tags["code"][1])
            elif tok.type in ("softbreak", "hardbreak"):
                # through escape like any text: escape_latex turns the
                # newline itself into the LaTeX line break
                out.append(escape("\n"))
            else:  # text (and anything unexpected degrades to its text)
                out.append(escape(tok.content))
    return "".join(out)
