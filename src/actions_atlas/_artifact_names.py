"""Matching of artifact names that may hold `${{ }}` expressions or glob patterns.

An expression is only known at run time, so wherever one appears it stands for any text. Two names
match when some text could satisfy both. A name that is nothing but expressions is too vague for
that: it matches only a name with the same expressions, so `${{ matrix.name }}` does not claim every
literal name.
"""

import fnmatch
import re
from enum import Enum

_EXPRESSION = re.compile(r"\$\{\{.*?\}\}", re.DOTALL)
_CHAR_CLASS = re.compile(r"\[!?\]?[^\]]*\]")


class _Wild(Enum):
    """A position in a name that is not a fixed character."""

    RUN = "any run of characters"
    ONE = "any one character"


_Token = str | _Wild


def has_expression(name: str) -> bool:
    """Tell whether a name holds a `${{ }}` expression."""
    return _EXPRESSION.search(name) is not None


def names_match(upload: str, download_name: str) -> bool:
    """Tell whether an uploaded name and the `name` of a download can be the same artifact."""
    if only_expressions(upload) or only_expressions(download_name):
        return same_expressions(upload, download_name)
    return _overlap(_name_tokens(upload), _name_tokens(download_name))


def pattern_matches(upload: str, pattern: str) -> bool:
    """Tell whether an uploaded name can match the glob `pattern` of a download.

    Without an expression in the upload this is an exact glob match, so a character class is
    honoured; with one, a class is read as any single character.
    """
    if not has_expression(upload):
        return fnmatch.fnmatchcase(upload, _EXPRESSION.sub("*", pattern))
    return _overlap(_name_tokens(upload), _pattern_tokens(pattern))


def only_expressions(name: str) -> bool:
    """Tell whether a name holds expressions and no other text."""
    return has_expression(name) and not _EXPRESSION.sub("", name).strip()


def same_expressions(first: str, second: str) -> bool:
    """Tell whether two names are the same text once the space in expressions and the case go."""
    return _spelling(first) == _spelling(second)


def _spelling(name: str) -> str:
    """Normalise a name for comparison: no space around or inside an expression, any case."""
    return _EXPRESSION.sub(lambda found: re.sub(r"\s+", "", found.group()), name).strip().casefold()


def _name_tokens(name: str) -> tuple[_Token, ...]:
    """Split a literal name into characters, with each expression as a run wildcard."""
    tokens: list[_Token] = []
    for index, part in enumerate(_EXPRESSION.split(name)):
        if index:
            tokens.append(_Wild.RUN)
        tokens.extend(part)
    return tuple(tokens)


def _pattern_tokens(pattern: str) -> tuple[_Token, ...]:
    """Split a glob into characters and wildcards; an expression is a run wildcard."""
    tokens: list[_Token] = []
    for index, part in enumerate(_EXPRESSION.split(pattern)):
        if index:
            tokens.append(_Wild.RUN)
        position = 0
        while position < len(part):
            char = part[position]
            klass = _CHAR_CLASS.match(part, position) if char == "[" else None
            if klass:
                tokens.append(_Wild.ONE)
                position = klass.end()
                continue
            tokens.append(_Wild.RUN if char == "*" else _Wild.ONE if char == "?" else char)
            position += 1
    return tuple(tokens)


def _overlap(left: tuple[_Token, ...], right: tuple[_Token, ...]) -> bool:
    """Tell whether one text can match both token sequences."""
    rows, cols = len(left), len(right)
    fits = [[False] * (cols + 1) for _ in range(rows + 1)]
    fits[rows][cols] = True
    for i in range(rows, -1, -1):
        for j in range(cols, -1, -1):
            if i == rows and j == cols:
                continue
            a = left[i] if i < rows else None
            b = right[j] if j < cols else None
            if a is _Wild.RUN:
                fits[i][j] = fits[i + 1][j] or (j < cols and fits[i][j + 1])
            elif b is _Wild.RUN:
                fits[i][j] = fits[i][j + 1] or (i < rows and fits[i + 1][j])
            elif a is not None and b is not None:
                same = a == b or a is _Wild.ONE or b is _Wild.ONE
                fits[i][j] = same and fits[i + 1][j + 1]
    return fits[0][0]
