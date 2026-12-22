"""Rule table that tells which steps move files in or out of a workflow run.

A rule matches a step by the action it uses (`uses` for an external action, `action` for a local
one, by its key) or by a substring of its `run` script, and may require a `with` input to be set.
"""

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from .model import HandoffKind, Role

CONFIG_NAMES = ("actions-atlas.yml", ".actions-atlas.yml")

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
        ConfigError: The file cannot be read or parsed, or a rule in it is invalid.
    """
    if path is None:
        return DEFAULT_RULES
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError) as error:
        raise ConfigError(f"{path}: {error}") from error
    if not isinstance(data, dict):
        raise ConfigError(f"{path}: expected a mapping")
    declared = data.get("handoffs", [])
    if not isinstance(declared, list):
        raise ConfigError(f"{path}: handoffs must be a list")
    return DEFAULT_RULES + tuple(_parse_rule(i, raw) for i, raw in enumerate(declared))


def _parse_rule(index: int, raw: Any) -> Rule:
    """Validate one entry of the `handoffs` list and turn it into a `Rule`."""
    where = f"handoffs rule {index + 1}"
    if not isinstance(raw, dict):
        raise ConfigError(f"{where}: expected a mapping")
    unknown = set(raw) - _FIELDS
    if unknown:
        raise ConfigError(f"{where}: unknown field(s) {', '.join(sorted(map(str, unknown)))}")
    if sum(1 for matcher in _MATCHERS if raw.get(matcher)) != 1:
        raise ConfigError(f"{where}: set exactly one of uses, action, run")
    try:
        role = Role(raw.get("role"))
    except ValueError:
        raise ConfigError(f"{where}: role must be one of {', '.join(Role)}") from None
    for required in ("kind", "name"):
        if not isinstance(raw.get(required), str) or not raw[required]:
            raise ConfigError(f"{where}: {required} is required")
    if raw.get("input") is not None and not isinstance(raw["input"], str):
        raise ConfigError(f"{where}: input must be a string")
    return Rule(
        role=role,
        kind=raw["kind"],
        name=raw["name"],
        uses=raw.get("uses"),
        action=raw.get("action"),
        run=raw.get("run"),
        input=raw.get("input"),
    )
