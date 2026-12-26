"""Markdown for a reader that has only the text: escaping, links and descriptions."""

from __future__ import annotations

import re
from collections.abc import Collection

from markupsafe import Markup

from ._links import PageLinks, markdown_path
from ._text import Prose

# Underscores inside a word and lone tildes mean nothing in Markdown, so they stay readable.
_SPECIAL = re.compile(r"[\\`*\[\]<|]|(?<![^\W_])_|_(?![^\W_])|~(?=~)|&(?=#?\w+;)")
# What makes a line a heading, quote, list item or rule when it opens one.
_BLOCK_MARK = re.compile(r"^([#>+=-]|~)|^(\d{1,9})([.)])(?=\s|$)")
_BACKTICKS = re.compile(r"`+")
_URL_UNSAFE = re.compile(r"[\s()<>]")
_PARAGRAPH_BREAK = re.compile(r"\n\s*\n")
_LINE_BREAK = re.compile(r"\s*\n\s*")


def one_line(text: str) -> str:
    """The text on one line, its runs of white space collapsed."""
    return " ".join(text.split())


def escape_text(text: str) -> str:
    """One line of repository text that cannot open a structure where it stands mid-line."""
    return _SPECIAL.sub(lambda found: "\\" + found.group(), one_line(text))


def escape_start(line: str) -> str:
    """Escape the mark that would turn an already escaped line into a block."""
    return _BLOCK_MARK.sub(
        lambda found: (
            f"\\{found.group(1)}" if found.group(1) else f"{found.group(2)}\\{found.group(3)}"
        ),
        line,
    )


def _longest_backticks(text: str) -> int:
    return max(map(len, _BACKTICKS.findall(text)), default=0)


def code_span(value: str) -> str:
    """A value as inline code, exactly as written unless it has to be joined into one line."""
    text = value if value.splitlines() == [value] else one_line(value)
    if not text:
        return '`""`'
    fence = "`" * (_longest_backticks(text) + 1)
    # A reader takes one space off each side when both have one, so those need one more.
    spaced = text.startswith(" ") and text.endswith(" ") and text.strip(" ")
    pad = " " if spaced or text.startswith("`") or text.endswith("`") else ""
    return f"{fence}{pad}{text}{pad}{fence}"


def code_fence(code: str, language: str) -> str:
    """A fenced block whose fence is longer than any run of backticks inside."""
    fence = "`" * max(3, _longest_backticks(code) + 1)
    return f"{fence}{language}\n{code}\n{fence}"


def link(label: str, href: str) -> str:
    """A link; `label` is Markdown already."""
    target = _URL_UNSAFE.sub(lambda found: f"%{ord(found.group()):02X}", href)
    return f"[{label}]({target})"


class MarkdownLinks(PageLinks):
    """Links between the Markdown copies of the pages, as seen from one file."""

    def to(self, path: str) -> str:
        """Link to a path inside the site; a page is linked by its Markdown copy."""
        return super().to(markdown_path(path))


class MarkdownProse(Prose):
    """Renders descriptions as Markdown, linking what the HTML pages link.

    The results are wrapped in `Markup` only so that they fit the page views.
    """

    def inline(self, text: str, links: PageLinks, plain: Collection[str] = ()) -> Markup:
        """Text on one line; see `Prose.inline`."""
        return self._render(_LINE_BREAK.sub(" ", text.strip()), links, plain)

    def block(self, text: str, links: PageLinks, plain: Collection[str] = ()) -> Markup:
        """Text split into paragraphs separated by an empty line."""
        paragraphs = (_LINE_BREAK.sub(" ", p).strip() for p in _PARAGRAPH_BREAK.split(text.strip()))
        return Markup("\n\n".join(str(self._render(p, links, plain)) for p in paragraphs if p))

    def text(self, value: str) -> Markup:
        """Repository text with no links."""
        return Markup(escape_text(value))

    def link(self, name: str, href: str) -> Markup:
        """A link to another page, by name."""
        return Markup(link(escape_text(name), href))

    def _render(self, text: str, links: PageLinks, plain: Collection[str]) -> Markup:
        out = []
        for index, part in enumerate(self._split_code(text)):
            if index % 2:
                out.append(self._link(part, links, plain) or code_span(part))
                continue
            pieces = self._bare.split(part) if self._bare else [part]
            for number, piece in enumerate(pieces):
                found = self._link(piece, links, plain) if number % 2 else None
                out.append(found or _escape_piece(piece))
        return Markup(escape_start("".join(map(str, out))))


def _escape_piece(piece: str) -> str:
    """Escape a part of a line, keeping the spaces that separate it from its neighbours."""
    if not piece.strip():
        return " " if piece else ""
    lead = " " if piece[0].isspace() else ""
    tail = " " if piece[-1].isspace() else ""
    return f"{lead}{escape_text(piece)}{tail}"
