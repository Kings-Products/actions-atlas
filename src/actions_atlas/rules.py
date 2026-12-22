"""Rule table that tells which steps move files in or out of a workflow run.

A rule matches a step by the action it uses (`uses` for an external action, `action` for a local
one, by its key) or by a substring of its `run` script, and may require a `with` input to be set.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

CONFIG_NAMES = ("actions-atlas.yml", ".actions-atlas.yml")
ROLES = ("exit", "entry")
_FIELDS = {"uses", "action", "run", "input", "role", "kind", "name"}
_MATCHERS = ("uses", "action", "run")


class ConfigError(ValueError):
    """The config file is not valid."""


@dataclass(frozen=True)
class Rule:
    role: str
    kind: str
    name: str
    uses: str | None = None
    action: str | None = None
    run: str | None = None
    input: str | None = None


DEFAULT_RULES: tuple[Rule, ...] = (
    Rule("exit", "release-asset", "files attached to the release", run="gh release upload"),
    Rule("exit", "pages", "GitHub Pages artifact", uses="actions/upload-pages-artifact"),
    Rule("exit", "pages", "GitHub Pages deployment", uses="actions/deploy-pages"),
    Rule(
        "exit",
        "release-asset",
        "files attached to the release",
        uses="softprops/action-gh-release",
        input="files",
    ),
)


def find_config(root: Path) -> Path | None:
    for name in CONFIG_NAMES:
        if (root / name).is_file():
            return root / name
    return None


def _rule(index: int, raw: Any) -> Rule:
    where = f"handoffs rule {index + 1}"
    if not isinstance(raw, dict):
        raise ConfigError(f"{where}: expected a mapping")
    unknown = set(raw) - _FIELDS
    if unknown:
        raise ConfigError(f"{where}: unknown field(s) {', '.join(sorted(map(str, unknown)))}")
    matchers = [m for m in _MATCHERS if raw.get(m)]
    if len(matchers) != 1:
        raise ConfigError(f"{where}: set exactly one of uses, action, run")
    if raw.get("role") not in ROLES:
        raise ConfigError(f"{where}: role must be one of {', '.join(ROLES)}")
    for field in ("kind", "name"):
        if not isinstance(raw.get(field), str) or not raw[field]:
            raise ConfigError(f"{where}: {field} is required")
    if raw.get("input") is not None and not isinstance(raw["input"], str):
        raise ConfigError(f"{where}: input must be a string")
    return Rule(**{field: raw.get(field) for field in _FIELDS})


def load_rules(path: Path | None) -> tuple[Rule, ...]:
    """Default rules followed by the ones declared in the config file, if any."""
    if path is None:
        return DEFAULT_RULES
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError) as error:
        raise ConfigError(f"{path}: {error}") from error
    if not isinstance(data, dict):
        raise ConfigError(f"{path}: expected a mapping")
    raw_rules = data.get("handoffs", [])
    if not isinstance(raw_rules, list):
        raise ConfigError(f"{path}: handoffs must be a list")
    return DEFAULT_RULES + tuple(_rule(i, raw) for i, raw in enumerate(raw_rules))
