"""Inline formatting for prose: **bold**, *italic*, ++underline++, `mono`.

A CommonMark inline SUBSET via markdown-it-py (the reference CommonMark
implementation for Python), parsed on the "zero" preset with only
emphasis, backslash-escapes, newlines and inline code enabled. Links,
images, headings and raw HTML never parse - prose stays prose, a stray
'#' or '[' means nothing. Inline code (`monospace`) keeps its content
LITERAL per CommonMark - no nested formatting, no backslash escapes.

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


_md = (
    MarkdownIt("zero")
    .enable(["emphasis", "escape", "newline", "backticks"])
    .enable(["balance_pairs", "fragments_join"], ignoreInvalid=True)
    .use(_ins_plugin)
)

TAGS_HTML = {
    "strong": ("<strong>", "</strong>"),
    "em": ("<em>", "</em>"),
    "ins": ("<u>", "</u>"),
    "code": ("<code>", "</code>"),
}
# \underline is core LaTeX (no extra package); note it does not wrap
# across lines - fine for the short phrases prose emphasis is for
TAGS_LATEX = {
    "strong": ("\\textbf{", "}"),
    "em": ("\\emph{", "}"),
    "ins": ("\\underline{", "}"),
    "code": ("\\texttt{", "}"),
}
# plain text drops the markers ("**word**" prints as "word")
TAGS_PLAIN = {"strong": ("", ""), "em": ("", ""), "ins": ("", ""), "code": ("", "")}

_OPEN_CLOSE = {
    "strong_open": ("strong", 0), "strong_close": ("strong", 1),
    "em_open": ("em", 0), "em_close": ("em", 1),
    "ins_open": ("ins", 0), "ins_close": ("ins", 1),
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
