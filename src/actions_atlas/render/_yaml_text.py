"""Values written back as YAML text, for the snippets a reader pastes into a workflow."""

from __future__ import annotations

import json
from typing import Any

from .._yaml import ParseError, load_yaml

_COMMENT = "# "
_BLOCK_INDENT = "  "


def entry_lines(
    name: str, value: Any, indent: int, commented: bool = False, note: str = ""
) -> list[str]:
    """The lines of one `name: value` entry of a mapping, valid YAML with the same value.

    A value that plain text would change (`'3.10'`, `'true'`, an empty string) is quoted, a
    multi-line text becomes a block scalar, and a list or mapping is written in flow style.

    Args:
        name: The key.
        value: The value as the YAML loader returns it.
        indent: Spaces before the key.
        commented: Put `# ` after the indent of every line, so removing it restores the entry.
        note: A trailing comment for the first line, without the `#`.

    Returns:
        One line, or the header and the body of a block scalar.
    """
    key = _quoted_if_needed(name, "{}: v", {name: "v"})
    lines = _block(key, value) or [f"{key}: {_inline(value)}"]
    if note:
        lines[0] += f"  # {note}"
    pad = " " * indent
    return [_commented(pad, line) if commented else pad + line if line else "" for line in lines]


def _commented(pad: str, line: str) -> str:
    return f"{pad}{_COMMENT}{line}" if line else f"{pad}#"


def _inline(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if value is None:
        return "null"
    if isinstance(value, int | float):
        return str(value)
    if isinstance(value, str):
        return _quoted_if_needed(value, "k: {}", {"k": value})
    return json.dumps(value, ensure_ascii=False)


def _quoted_if_needed(text: str, document: str, expected: dict[str, str]) -> str:
    """The text as a plain scalar when `document` reads back as `expected`, else quoted."""
    if text == "":
        return '""'
    single = "'" + text.replace("'", "''") + "'"
    for candidate in (text, single, json.dumps(text, ensure_ascii=False)):
        try:
            if load_yaml(document.format(candidate)) == expected:
                return candidate
        except ParseError:
            continue
    return json.dumps(text, ensure_ascii=False)


def _block(key: str, value: Any) -> list[str] | None:
    """A multi-line text as a literal block scalar, or None when it cannot be one."""
    if not isinstance(value, str) or "\n" not in value:
        return None
    if any(ord(c) < 32 and c not in "\n\t" for c in value) or "\x7f" in value:
        return None
    body = value.rstrip("\n")
    if not body.strip():
        return None
    trailing = len(value) - len(body)
    chomp = "-" if trailing == 0 else "+" if trailing > 1 else ""
    first = next(line for line in body.split("\n") if line.strip())
    indicator = str(len(_BLOCK_INDENT)) if first[0] in " \t" else ""
    lines = [f"{key}: |{indicator}{chomp}"]
    lines += [_BLOCK_INDENT + line if line else "" for line in body.split("\n")]
    lines += [""] * (trailing - 1 if trailing > 1 else 0)
    document = "\n".join(lines) + "\n"
    try:
        loaded = load_yaml(document)
    except ParseError:
        return None
    return lines if isinstance(loaded, dict) and list(loaded.values()) == [value] else None
