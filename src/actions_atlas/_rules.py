"""Rule table that tells which steps move files in or out of a workflow run.

A rule matches a step by the action it uses (`uses` for an external action, `action` for a local
one, by its key) or by a substring of its `run` script, and may require a `with` input to be set.
"""

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ._yaml import ParseError, load_yaml
from .model import HandoffKind, Role

CONFIG_NAMES = ("actions-atlas.yml", ".actions-atlas.yml")

_TOP_LEVEL_KEYS = frozenset({"handoffs"})
_FIELDS = frozenset({"uses", "action", "run", "input", "role", "kind", "name"})
_MATCHERS = ("uses", "action", "run")


class ConfigError(ValueError):
    """The config file is not valid."""


@dataclass(frozen=True, slots=True)
class Rule:
    """A step pattern and what it does to the run: send files out or bring them in."""

    role: Role
    kind: HandoffKind | str
    name: str
    uses: str | None = None
    """External action, without `@ref`."""
    action: str | None = None
    """Local action, by its key."""
    run: str | None = None
    """Substring of the step's `run` script."""
    input: str | None = None
    """A `with` input that must be set for the rule to match."""


DEFAULT_RULES: tuple[Rule, ...] = (
    Rule(
        Role.EXIT,
        HandoffKind.RELEASE_ASSET,
        "files attached to the release",
        run="gh release upload",
    ),
    Rule(
        Role.EXIT,
        HandoffKind.PAGES,
        "GitHub Pages artifact",
        uses="actions/upload-pages-artifact",
    ),
    Rule(Role.EXIT, HandoffKind.PAGES, "GitHub Pages deployment", uses="actions/deploy-pages"),
    Rule(
        Role.EXIT,
        HandoffKind.RELEASE_ASSET,
        "files attached to the release",
        uses="softprops/action-gh-release",
        input="files",
    ),
)


def find_config(root: Path) -> Path | None:
    """Return the rules file at the root of a repository, or None when there is none."""
    return next((root / name for name in CONFIG_NAMES if (root / name).is_file()), None)


def load_rules(path: Path | None) -> tuple[Rule, ...]:
    """Return the default rules followed by the ones declared in a config file.

    Args:
        path: The config file, or None for the default rules alone.

    Raises:
        ConfigError: The file cannot be read as UTF-8 or parsed, has a key or a rule field this
            tool does not know, or a rule holds a value of the wrong type.
    """
    if path is None:
        return DEFAULT_RULES
    try:
        data = load_yaml(path.read_bytes().decode("utf-8-sig"))
    except (OSError, UnicodeDecodeError, ParseError) as error:
        raise ConfigError(f"{path}: {error}") from error
    if data is None:
        data = {}
    if not isinstance(data, dict):
        raise ConfigError(f"{path}: expected a mapping")
    unknown = set(data) - _TOP_LEVEL_KEYS
    if unknown:
        raise ConfigError(f"{path}: unknown key(s) {_names(unknown)}")
    declared = data.get("handoffs", [])
    if not isinstance(declared, list):
        raise ConfigError(f"{path}: handoffs must be a list")
    return DEFAULT_RULES + tuple(_parse_rule(i, raw) for i, raw in enumerate(declared))


def _names(keys: set[Any]) -> str:
    """List keys of a mapping, sorted, as text."""
    return ", ".join(sorted(map(str, keys)))


def _parse_rule(index: int, raw: Any) -> Rule:
    """Validate one entry of the `handoffs` list and turn it into a `Rule`."""
    where = f"handoffs rule {index + 1}"
    if not isinstance(raw, dict):
        raise ConfigError(f"{where}: expected a mapping")
    unknown = set(raw) - _FIELDS
    if unknown:
        raise ConfigError(f"{where}: unknown field(s) {_names(unknown)}")
    given = [matcher for matcher in _MATCHERS if matcher in raw]
    if len(given) != 1:
        raise ConfigError(f"{where}: set exactly one of uses, action, run")
    for text in (given[0], "kind", "name"):
        _require_text(where, raw, text)
    if raw.get("input") is not None:
        _require_text(where, raw, "input")
    if "@" in raw.get("uses", ""):
        raise ConfigError(f"{where}: uses must not contain @ref")
    return Rule(
        role=_parse_role(where, raw.get("role")),
        kind=raw["kind"],
        name=raw["name"],
        uses=raw.get("uses"),
        action=raw.get("action"),
        run=raw.get("run"),
        input=raw.get("input"),
    )


def _require_text(where: str, raw: dict[Any, Any], field: str) -> None:
    """Raise unless the field is set to a non-empty string."""
    if field not in raw:
        raise ConfigError(f"{where}: {field} is required")
    if not isinstance(raw[field], str):
        raise ConfigError(f"{where}: {field} must be a string")
    if not raw[field]:
        raise ConfigError(f"{where}: {field} must not be empty")


def _parse_role(where: str, value: Any) -> Role:
    """Return the role named by a rule, or raise."""
    try:
        return Role(value)
    except (ValueError, TypeError):
        raise ConfigError(f"{where}: role must be one of {', '.join(Role)}") from None
