"""YAML loading that never raises past `ParseError`, and conversion to JSON-safe values."""

import datetime
from pathlib import Path
from typing import Any

import yaml

# The C loader is several times faster; the pure Python one is the fallback when libyaml is absent.
_Loader = getattr(yaml, "CSafeLoader", yaml.SafeLoader)


class ParseError(Exception):
    """A file that cannot be used; the message is the reason reported in `skipped`."""


def load_mapping(path: Path) -> tuple[dict[Any, Any], str]:
    """Parse a YAML file whose root must be a mapping.

    Args:
        path: The file to read. Invalid UTF-8 is replaced rather than rejected.

    Returns:
        The parsed mapping and the raw text.

    Raises:
        ParseError: The file is unreadable, is not valid YAML or does not hold a mapping.
    """
    try:
        text = path.read_bytes().decode("utf-8-sig", errors="replace")
        data = yaml.load(text, Loader=_Loader)
    except yaml.YAMLError as error:
        message = str(error).strip()
        detail = message.splitlines()[0] if message else type(error).__name__
        raise ParseError(f"invalid YAML: {detail}") from error
    except (OSError, RecursionError, ValueError) as error:
        raise ParseError(f"unreadable: {error}") from error
    if not isinstance(data, dict):
        raise ParseError("not a YAML mapping")
    return data, text


def jsonable(value: Any) -> Any:
    """Make a parsed YAML tree JSON-safe: string keys, ISO dates, no YAML-only types."""
    if isinstance(value, dict):
        return {_text_key(key): jsonable(item) for key, item in value.items()}
    if isinstance(value, list | tuple | set):
        return [jsonable(item) for item in value]
    if isinstance(value, datetime.date | datetime.datetime):
        return value.isoformat()
    if value is None or isinstance(value, str | int | float | bool):
        return value
    return str(value)


def _text_key(key: Any) -> str:
    """Spell a mapping key the way YAML 1.2 would: booleans lower-case, anything else as text."""
    if isinstance(key, bool):
        return "true" if key else "false"
    return key if isinstance(key, str) else str(key)
