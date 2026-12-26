"""Text helpers: tolerant readers of YAML values and rich text with links to known names."""

from __future__ import annotations

import json
import re
from collections.abc import Collection, Iterable, Mapping
from typing import Any

from markupsafe import Markup, escape

from ._links import PageIndex, PageLinks

_CODE_SPAN = re.compile(r"`([^`]+)`")
_PARAGRAPH_BREAK = re.compile(r"\n\s*\n")
_LINE_BREAK = re.compile(r"\s*\n\s*")


def plural(count: int, noun: str, plural_noun: str | None = None) -> str:
    """The count with its noun: `1 input`, `2 inputs`; pass `plural_noun` for irregular plurals."""
    return f"{count} {noun if count == 1 else plural_noun or noun + 's'}"


def mapping(value: Any) -> dict[str, Any]:
    """The value when it is a mapping, else an empty one."""
    return dict(value) if isinstance(value, Mapping) else {}


def as_list(value: Any) -> list[Any]:
    """Wrap a scalar in a list; None becomes an empty list."""
    if value is None:
        return []
    return list(value) if isinstance(value, list) else [value]


def text_of(value: Any) -> str | None:
    """A non-empty string for a scalar YAML value, else None."""
    if value is None or isinstance(value, Mapping | list):
        return None
    result = str(value).strip()
    return result or None


def condition_of(source: Mapping[str, Any]) -> str | None:
    """The text of the `if:` key of a job or step, `false` included; None when there is none."""
    value = source.get("if")
    if isinstance(value, bool):
        return "true" if value else "false"
    return text_of(value)


def is_required(spec: Mapping[str, Any]) -> bool:
    """Whether an input or secret is required: `true`, or the text `true` in any case."""
    required = spec.get("required")
    return required is True or (isinstance(required, str) and required.strip().lower() == "true")


def show(value: Any) -> str:
    """A YAML value for display: empty text stays visible, long text is cut after its first line."""
    if isinstance(value, bool):
        return "true" if value else "false"
    if value is None:
        return "null"
    if isinstance(value, Mapping | list):
        return json.dumps(value, ensure_ascii=False)
    result = str(value)
    lines = [line for line in result.splitlines() if line.strip()]
    if not lines:
        return json.dumps(result)
    return lines[0] + (" …" if len(lines) > 1 else "")


class Prose:
    """Renders descriptions as HTML, linking names of the repository's own actions and workflows."""

    def __init__(self, pages: PageIndex, names: Iterable[str]) -> None:
        self._pages = pages
        linkable = sorted({n for n in names if "-" in n or "/" in n}, key=len, reverse=True)
        self._bare = (
            re.compile(r"(?<![\w/.-])(" + "|".join(map(re.escape, linkable)) + r")(?![\w/-])")
            if linkable
            else None
        )

    def inline(self, text: str, links: PageLinks, plain: Collection[str] = ()) -> Markup:
        """Text on one line.

        Args:
            text: Description as written; backtick spans become `<code>`.
            links: Link builder of the page being rendered.
            plain: Names that stay plain text (the page's own, or its job ids).
        """
        return self._render(_LINE_BREAK.sub(" ", text.strip()), links, plain)

    def block(self, text: str, links: PageLinks, plain: Collection[str] = ()) -> Markup:
        """Text split into one `<p>` per paragraph."""
        paragraphs = (_LINE_BREAK.sub(" ", p).strip() for p in _PARAGRAPH_BREAK.split(text.strip()))
        return Markup("").join(
            Markup("<p>{}</p>").format(self._render(p, links, plain)) for p in paragraphs if p
        )

    def text(self, value: str) -> Markup:
        """Repository text with no links."""
        return escape(value)

    def link(self, name: str, href: str) -> Markup:
        """A link to another page, by name."""
        return Markup('<a class="id" href="{}">{}</a>').format(href, name)

    def _split_code(self, text: str) -> list[str]:
        """Split text so that the odd items are what its backtick spans hold."""
        return _CODE_SPAN.split(text)

    def _render(self, text: str, links: PageLinks, plain: Collection[str]) -> Markup:
        out = []
        for index, part in enumerate(self._split_code(text)):
            if index % 2:
                out.append(self._link(part, links, plain) or Markup("<code>{}</code>").format(part))
            else:
                out.append(self._link_bare(escape(part), links, plain))
        return Markup("").join(out)

    def _link_bare(self, escaped: Markup, links: PageLinks, plain: Collection[str]) -> Markup:
        if self._bare is None:
            return escaped
        replaced = self._bare.sub(
            lambda m: str(self._link(m.group(1), links, plain) or m.group(1)), str(escaped)
        )
        return Markup(replaced)

    def _link(self, name: str, links: PageLinks, plain: Collection[str]) -> Markup | None:
        if name in plain:
            return None
        if self._pages.has_action(name):
            href = links.action(name)
        elif self._pages.has_workflow(name):
            href = links.workflow(name)
        else:
            return None
        return self.link(name, href)
