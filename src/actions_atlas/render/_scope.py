"""Rewrites a style sheet so that its rules apply only inside the container of a host page.

Selectors are prefixed with the container, which every browser understands; `@scope` and CSS
nesting would ask more of the reader's browser and still need `:root`, `html`, `body` and the
theme attributes rewritten.
"""

from __future__ import annotations

import re
from collections.abc import Iterator

from .._rules import HostTheme

CONTAINER = ".actions-atlas"
# The marks of a dark theme that site generators put on `html` or `body`.
_DARK_MARKS = ('[data-theme="dark"]', '[data-md-color-scheme="slate"]', ".dark")


def _condition(qualifier: str) -> str:
    """What `body` must satisfy for a mark that the host page puts on `html` or on `body`."""
    if qualifier.startswith(":not("):
        # A mark that must be absent has to be absent from both.
        return f"{qualifier}:is(html{qualifier} > body)"
    return f":is(html{qualifier} > body, body{qualifier})"


_DARK = _condition(f":is({', '.join(_DARK_MARKS)})")
# A theme that follows the system says so with `auto`.
_DARK_BY_SYSTEM = '[data-theme="auto"]'
_NEVER = f"{CONTAINER}:not(*)"

_GROUPING_RULES = ("@media", "@supports", "@container", "@layer", "@starting-style")
_STRING_OR_COMMENT = re.compile(
    r""""(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*'|/\*.*?(?:\*/|$)""", re.S
)
_ROOT_NAME = r"(?::root|html|body)(?![-\w])"
# `:is(html, body)` and `:where(:root)` name the root as much as the plain form does.
_ROOT = re.compile(rf"{_ROOT_NAME}|:(?:is|where)\(\s*(?:{_ROOT_NAME}\s*,\s*)*{_ROOT_NAME}\s*\)")
_QUALIFIER = re.compile(
    r"\.(?:[-\w]|\\.)+|#(?:[-\w]|\\.)+|\[[^\]]*\]|::?[-\w]+(?:\((?:[^()]|\([^()]*\))*\))?"
)
# `:where(:root:not(...))` wraps a root with a condition, to weigh nothing.
_WRAPPED_ROOT = re.compile(r"^:where\((:root(?::not\([^()]*\))+)\)")
_DARK_QUALIFIER = re.compile(
    r"""\.dark(?![-\w])|\[data-theme=["']?dark["']?\]|\[data-md-color-scheme=["']?slate["']?\]"""
)
_LIGHT_QUALIFIER = re.compile(
    r"""\.light(?![-\w])|\[data-theme=["']?light["']?\]"""
    r"""|\[data-md-color-scheme=["']?default["']?\]"""
)


def scope_css(css: str, theme: HostTheme = HostTheme.AUTO) -> str:
    """Prefix every selector of a sheet with the container.

    `:root`, `html` and `body` become the container itself, and a dark-theme selector follows the
    marks of the host page (or the configured theme). `@keyframes`, `@font-face` and statements
    such as `@import` are kept as written.

    Args:
        css: The sheet.
        theme: The configured theme.

    Returns:
        The scoped sheet, without comments.
    """
    plain = _STRING_OR_COMMENT.sub(lambda m: " " if m.group().startswith("/*") else m.group(), css)
    return "".join(_scoped(plain, theme))


def _scoped(css: str, theme: HostTheme) -> Iterator[str]:
    for prelude, body in _statements(css):
        if body is None:
            yield f"{prelude};\n"
        elif prelude.startswith("@"):
            if prelude.split("(")[0].split()[0] in _GROUPING_RULES:
                body = "\n" + "".join(_scoped(body, theme))
            yield f"{prelude} {{{body}}}\n"
        else:
            yield from _rule(prelude, body, theme)


def _rule(prelude: str, body: str, theme: HostTheme) -> Iterator[str]:
    """One style rule, plus its copy for a host that follows the system theme."""
    selectors = [_scope_selector(part, theme) for part in _split(prelude, ",")]
    yield f"{', '.join(selectors)} {{{body}}}\n"
    by_system = [s.replace(_DARK, _DARK_BY_SYSTEM) for s in selectors if _DARK in s]
    if by_system:
        yield f"@media (prefers-color-scheme: dark) {{ {', '.join(by_system)} {{{body}}} }}\n"


def _scope_selector(selector: str, theme: HostTheme) -> str:
    """One selector of a list, as seen from inside the container."""
    rest = _WRAPPED_ROOT.sub(r"\1", selector.strip())
    if rest.startswith(CONTAINER):
        return rest
    qualifiers: list[str] = []
    rooted = False
    # Peel `html`, `body` and `:root` off the front: the container stands for all of them.
    while True:
        root = _ROOT.match(rest)
        leading = _QUALIFIER.match(rest)
        theme_mark = leading and (
            _DARK_QUALIFIER.fullmatch(leading.group())
            or _LIGHT_QUALIFIER.fullmatch(leading.group())
        )
        if not root and not theme_mark:
            break
        rooted = True
        position = root.end() if root else 0
        while found := _QUALIFIER.match(rest, position):
            qualifiers.append(found.group())
            position = found.end()
        remainder = rest[position:].lstrip()
        combinator = remainder[:1] if remainder[:1] in (">", "~", "+") else ""
        following = remainder[len(combinator) :].lstrip()
        if not _ROOT.match(following):
            rest = remainder
            break
        rest = following
    if not rooted:
        return f"{CONTAINER} {rest}"
    dark = [q for q in qualifiers if _DARK_QUALIFIER.fullmatch(q)]
    conditions = [
        _condition(q) for q in qualifiers if q not in dark and not _LIGHT_QUALIFIER.fullmatch(q)
    ]
    base = CONTAINER
    if dark and theme is HostTheme.LIGHT:
        base = _NEVER
    elif dark and theme is HostTheme.AUTO:
        conditions.append(_DARK)
    if conditions:
        base = f"body{''.join(conditions)} {base}"
    return f"{base} {rest}" if rest else base


def _statements(css: str) -> Iterator[tuple[str, str | None]]:
    """The top-level statements of a sheet: a prelude and its block, None for a `;` statement."""
    start = opened = depth = parentheses = 0
    prelude = ""
    for position, char in _structure(css):
        if char in "()":
            # An address without quotes, as in `url(...)`, may hold a `;`.
            parentheses = max(parentheses + (1 if char == "(" else -1), 0)
        elif char == "{":
            if depth == 0:
                prelude, opened = css[start:position].strip(), position + 1
            depth += 1
        elif char == "}" and depth:
            depth -= 1
            if depth == 0:
                yield prelude, css[opened:position]
                start = position + 1
        elif char == ";" and depth == parentheses == 0:
            yield css[start:position].strip(), None
            start = position + 1


def _split(text: str, separator: str) -> list[str]:
    """Split on a separator that is outside strings, parentheses and brackets."""
    parts, start, depth = [], 0, 0
    for position, char in _structure(text):
        if char in "([":
            depth += 1
        elif char in ")]":
            depth -= 1
        elif char == separator and depth == 0:
            parts.append(text[start:position])
            start = position + 1
    return [*parts, text[start:]]


def _structure(css: str) -> Iterator[tuple[int, str]]:
    """Every character that is not part of a string or of an escape, with its position."""
    quote = ""
    escaped = False
    for position, char in enumerate(css):
        if escaped:
            escaped = False
        elif char == "\\":
            escaped = True
        elif quote:
            quote = "" if char == quote else quote
        elif char in "\"'":
            quote = char
        else:
            yield position, char
