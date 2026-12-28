"""YAML loading that never raises past `ParseError`, and conversion to JSON-safe values.

GitHub reads workflow files as YAML 1.2 (core schema), not as the YAML 1.1 that PyYAML implements:
`on`, `off`, `yes` and `no` are plain strings, `0755` is the number 755 and `1:30` is a string. The
loader here resolves plain scalars the 1.2 way. The 1.1 value (`=`) and merge (`<<`) types are not
part of the 1.2 core schema, and GitHub's own parser does not enable merge keys, so `=` is text and
`<<` is an ordinary key.
"""

import datetime
import math
import re
from pathlib import Path
from typing import Any

import yaml

# The C loader is several times faster; the pure Python one is the fallback when libyaml is absent.
_BaseLoader = getattr(yaml, "CSafeLoader", yaml.SafeLoader)

_BOOL = re.compile(r"^(?:true|True|TRUE|false|False|FALSE)$")
_INT = re.compile(r"^(?:[-+]?[0-9]+|0o[0-7]+|0x[0-9a-fA-F]+)$")
_FLOAT = re.compile(
    r"^(?:[-+]?(?:\.[0-9]+|[0-9]+(?:\.[0-9]*)?)(?:[eE][-+]?[0-9]+)?"
    r"|[-+]?\.(?:inf|Inf|INF)|\.(?:nan|NaN|NAN))$"
)
_REPLACED_TAGS = frozenset(
    {
        "tag:yaml.org,2002:bool",
        "tag:yaml.org,2002:int",
        "tag:yaml.org,2002:float",
        "tag:yaml.org,2002:timestamp",
        "tag:yaml.org,2002:value",
        "tag:yaml.org,2002:merge",
    }
)

# A tree that aliases expand past this many values is an attack, not a workflow.
MAX_NODES = 500_000
MAX_DEPTH = 200


class ParseError(Exception):
    """A file that cannot be used; the message is the reason reported in `skipped`."""


def _construct_int(loader: yaml.SafeLoader, node: yaml.Node) -> int:
    """Build an int from a YAML 1.2 core integer: decimal with any leading zeros, `0o` or `0x`.

    Raises:
        ValueError: The number has more digits than the interpreter can write as text.
    """
    text = str(loader.construct_scalar(node))
    if text[:2] in ("0o", "0x"):
        number = int(text[2:], 8 if text[1] == "o" else 16)
    else:
        number = int(text, 10)
    # Base 8 and 16 parse past the digit limit, and printing the number later would then crash.
    str(number)
    return number


def _core_resolvers() -> dict[str, list[tuple[str, re.Pattern[str]]]]:
    """Copy the base loader's implicit resolvers without the YAML 1.1 ones that 1.2 changed."""
    copied = {}
    for first, resolvers in _BaseLoader.yaml_implicit_resolvers.items():
        kept = [item for item in resolvers if item[0] not in _REPLACED_TAGS]
        if kept:
            copied[first] = kept
    return copied


class _Yaml12Loader(_BaseLoader):
    """A safe loader whose implicit scalars (bool, int, float, null) follow YAML 1.2 core."""

    yaml_implicit_resolvers = _core_resolvers()


def _register_implicit(tag: str, pattern: re.Pattern[str], first: str) -> None:
    """Resolve plain scalars that match `pattern` and start with one of `first` to `tag`."""
    for char in first:
        _Yaml12Loader.yaml_implicit_resolvers.setdefault(char, []).append((tag, pattern))


_register_implicit("tag:yaml.org,2002:bool", _BOOL, "tTfF")
_register_implicit("tag:yaml.org,2002:int", _INT, "-+0123456789")
_register_implicit("tag:yaml.org,2002:float", _FLOAT, "-+0123456789.")
_Yaml12Loader.add_constructor("tag:yaml.org,2002:int", _construct_int)


def load_yaml(text: str) -> Any:
    """Parse YAML text with the YAML 1.2 rules.

    Raises:
        ParseError: The text is not valid YAML, or is nested too deeply to read.
    """
    try:
        _check_depth(text)
        return yaml.load(text, Loader=_Yaml12Loader)
    except yaml.YAMLError as error:
        message = str(error).strip()
        detail = message.splitlines()[0] if message else type(error).__name__
        raise ParseError(f"invalid YAML: {detail}") from error
    except (RecursionError, ValueError) as error:
        raise ParseError(f"unreadable: {error or type(error).__name__}") from error
    except (AttributeError, IndexError, KeyError, OverflowError, TypeError) as error:
        # PyYAML's constructors do not check the text of an explicit tag such as `!!bool maybe`.
        raise ParseError("invalid YAML: a value does not fit its tag") from error


def _check_depth(text: str) -> None:
    """Refuse a document nested past `MAX_DEPTH` before it is built.

    Building a tree recurses once per level, and a deep enough one overflows the C stack of the
    interpreter, which a `RecursionError` cannot catch. The events of the parser are flat, so
    counting their starts and ends costs no recursion.

    Raises:
        ParseError: The nesting is too deep.
        yaml.YAMLError: The text is not valid YAML.
    """
    loader = _Yaml12Loader(text)
    depth = 0
    try:
        while loader.check_event():
            event = loader.get_event()
            if isinstance(event, yaml.CollectionStartEvent):
                depth += 1
                if depth > MAX_DEPTH:
                    raise ParseError("nested too deeply")
            elif isinstance(event, yaml.CollectionEndEvent):
                depth -= 1
    finally:
        loader.dispose()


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
        return parse_mapping(path.read_bytes())
    except OSError as error:
        raise ParseError(f"unreadable: {error}") from error


def parse_mapping(content: bytes) -> tuple[dict[Any, Any], str]:
    """Parse the bytes of a YAML file whose root must be a mapping; see `load_mapping`."""
    text = content.decode("utf-8-sig", errors="replace")
    data = load_yaml(text)
    if not isinstance(data, dict):
        raise ParseError("not a YAML mapping")
    return data, text


def jsonable(value: Any) -> Any:
    """Make a parsed YAML tree JSON-safe: string keys, ISO dates, finite numbers, plain values.

    Raises:
        ParseError: The tree contains itself through an alias, or aliases expand it past
            `MAX_NODES` values.
    """
    try:
        return _Converter().convert(value)
    except RecursionError as error:
        raise ParseError("nested too deeply") from error


class _Converter:
    """Converts one tree, counting values against alias bombs and watching the path for cycles."""

    def __init__(self) -> None:
        self._seen = 0
        self._path: set[int] = set()

    def convert(self, value: Any) -> Any:
        """Convert a value and everything below it."""
        self._seen += 1
        if self._seen > MAX_NODES:
            raise ParseError("aliases expand into too many values")
        if isinstance(value, dict | list | tuple | set):
            return self._container(value)
        if isinstance(value, datetime.date | datetime.datetime):
            return value.isoformat()
        if isinstance(value, float) and not math.isfinite(value):
            return _non_finite(value)
        if value is None or isinstance(value, str | int | float | bool):
            return value
        return str(value)

    def _container(self, value: dict[Any, Any] | list[Any] | tuple[Any, ...] | set[Any]) -> Any:
        if id(value) in self._path:
            raise ParseError("an alias refers to the node that contains it")
        self._path.add(id(value))
        try:
            if isinstance(value, dict):
                return {_text_key(key): self.convert(item) for key, item in value.items()}
            return [self.convert(item) for item in value]
        finally:
            self._path.discard(id(value))


def _non_finite(value: float) -> str:
    """Spell `.nan`, `.inf` and `-.inf` as YAML does, since JSON has no such numbers."""
    if math.isnan(value):
        return ".nan"
    return ".inf" if value > 0 else "-.inf"


def _text_key(key: Any) -> str:
    """Spell a mapping key the way YAML 1.2 would: `null`, booleans lower-case, else as text."""
    if key is None:
        return "null"
    if isinstance(key, bool):
        return "true" if key else "false"
    if isinstance(key, float) and not math.isfinite(key):
        return _non_finite(key)
    return key if isinstance(key, str) else str(key)
