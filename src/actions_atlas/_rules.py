"""The `actions-atlas.yml` config: the rule table, the folders left out, `llms` and `host`.

A rule tells which steps move files in or out of a workflow run. It matches a step by the action it
uses (`uses` for an external action, `action` for a local one) or by a substring of its `run`
script, and may require a `with` input to be set.
"""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, replace
from enum import StrEnum
from pathlib import Path, PurePosixPath
from typing import Any

from ._discovery import EXCLUDED_DIRS, action_key
from ._yaml import ParseError, load_yaml
from .model import Action, HandoffKind, Role

CONFIG_NAMES = ("actions-atlas.yml", ".actions-atlas.yml")

_TOP_LEVEL_KEYS = frozenset({"handoffs", "exclude", "llms", "host"})
_HOST_KEYS = frozenset({"group", "item", "current", "theme"})
_PLACEHOLDERS = {"group": ("{items}",), "item": ("{href}", "{label}")}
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
    """Local action by key, short name or folder path; `bind_actions` turns it into the key."""
    run: str | None = None
    """Substring of the step's `run` script."""
    input: str | None = None
    """A `with` input that must be set for the rule to match."""


class HostTheme(StrEnum):
    """Which theme the pages inside a host site take."""

    AUTO = "auto"
    """Dark when the host marks dark on `html` or `body`, else light."""
    LIGHT = "light"
    DARK = "dark"


@dataclass(frozen=True, slots=True)
class HostConfig:
    """What `host:` holds: how the pages fit into an existing site."""

    group: str | None = None
    """Markup of one menu group, with `{items}`; None for a nested list."""
    item: str | None = None
    """Markup of one menu entry, with `{href}` and `{label}`; None for a list item."""
    current: str = "current"
    """Class of the menu entry of the page being read."""
    theme: HostTheme = HostTheme.AUTO


@dataclass(frozen=True, slots=True)
class Config:
    """What `actions-atlas.yml` holds; without a file, the defaults."""

    rules: tuple[Rule, ...]
    """The built-in rules followed by the declared ones."""
    exclude: tuple[str, ...] = EXCLUDED_DIRS
    """Folder names or repository-relative paths left out of the scan; `exclude:` replaces them."""
    llms: bool = True
    """Whether the site is also published as Markdown, for AI readers."""
    host: HostConfig = HostConfig()
    """How the pages fit into an existing site, with `--host-page`."""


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


def load_config(path: Path | None) -> Config:
    """Read a config file.

    Args:
        path: The config file, or None for the defaults alone.

    Raises:
        ConfigError: The file cannot be read as UTF-8 or parsed, has a key or a rule field this
            tool does not know, or a value of the wrong type.
    """
    if path is None:
        return Config(DEFAULT_RULES)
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
    rules = DEFAULT_RULES + tuple(_parse_rule(i, raw) for i, raw in enumerate(declared))
    llms = data.get("llms", True)
    if not isinstance(llms, bool):
        raise ConfigError(f"{path}: llms must be true or false")
    exclude = _parse_exclude(path, data["exclude"]) if "exclude" in data else EXCLUDED_DIRS
    return Config(rules, exclude, llms, _parse_host(path, data.get("host")))


def _parse_host(path: Path, raw: Any) -> HostConfig:
    """Validate the `host` mapping: menu templates, the current class and the theme."""
    if raw is None:
        return HostConfig()
    if not isinstance(raw, dict):
        raise ConfigError(f"{path}: host must be a mapping")
    unknown = set(raw) - _HOST_KEYS
    if unknown:
        raise ConfigError(f"{path}: unknown host key(s) {_names(unknown)}")
    for field in raw:
        _require_text(f"{path}: host", raw, field)
    for field, placeholders in _PLACEHOLDERS.items():
        if field in raw and not all(name in raw[field] for name in placeholders):
            raise ConfigError(f"{path}: host: {field} must hold {' and '.join(placeholders)}")
    try:
        theme = HostTheme(raw.get("theme", HostTheme.AUTO))
    except ValueError:
        raise ConfigError(f"{path}: host: theme must be one of {', '.join(HostTheme)}") from None
    return HostConfig(raw.get("group"), raw.get("item"), raw.get("current", "current"), theme)


def bind_actions(
    rules: tuple[Rule, ...],
    actions: Mapping[str, Action],
    skipped: Iterable[str] = (),
) -> tuple[Rule, ...]:
    """Replace the `action` of each rule by the key of the local action it names.

    A rule may name an action by its key, its folder path or its short name (the path below a
    top-level `actions/` or `.github/actions/`). A key or a folder path wins over a short name, so
    a root `publish/` and an `actions/publish/` can each be named. A rule that names an action whose
    file could not be read is dropped: that file is already reported as skipped.

    Args:
        rules: The rules, with `action` as written in the config.
        actions: The readable local actions by key.
        skipped: The `action.yml` paths that could not be read.

    Raises:
        ConfigError: The name matches no action, or more than one.
    """
    unreadable = {name for source in skipped for name in _folder_names(source)}
    bound = []
    for rule in rules:
        if not rule.action:
            bound.append(rule)
        elif _clean_path(rule.action) not in unreadable or _has_action(rule, actions):
            bound.append(replace(rule, action=_find_action(rule, actions)))
    return tuple(bound)


def _has_action(rule: Rule, actions: Mapping[str, Action]) -> bool:
    """Tell whether any readable action answers to the name of the rule."""
    wanted = _clean_path(rule.action or "")
    return any(wanted in (key, *_folder_names(action.source)) for key, action in actions.items())


def _folder_names(source: str) -> tuple[str, str]:
    """Return the folder path and the short name of the action whose file is `source`."""
    folder = PurePosixPath(source).parent
    return folder.as_posix(), action_key(folder)


def _find_action(rule: Rule, actions: Mapping[str, Action]) -> str:
    """Return the key of the one action a rule names; a key or folder beats a short name."""
    wanted = _clean_path(rule.action or "")
    exact, short = [], []
    for key, action in actions.items():
        folder, short_name = _folder_names(action.source)
        if wanted in (key, folder):
            exact.append(key)
        elif wanted == short_name:
            short.append(key)
    found = exact or short
    if len(found) == 1:
        return found[0]
    where = f"handoffs rule '{rule.name}': action '{rule.action}'"
    if found:
        folders = ", ".join(PurePosixPath(actions[key].source).parent.as_posix() for key in found)
        raise ConfigError(
            f"{where} matches more than one action ({folders}); name one by its folder path"
        )
    known = ", ".join(sorted(actions)[:10]) or "none"
    raise ConfigError(f"{where} matches no action of the repository (actions: {known})")


def _clean_path(text: str) -> str:
    """Spell a folder as the model does: no `./` in front, no trailing slash."""
    return text.removeprefix("./").rstrip("/") or "."


def _parse_exclude(path: Path, raw: Any) -> tuple[str, ...]:
    """Validate the `exclude` list: folder names or repository-relative paths.

    A single name written as `./name` or `name/` points at the root, so it is kept as `./name`;
    a bare name is a folder of that name at any depth.
    """
    if not isinstance(raw, list):
        raise ConfigError(f"{path}: exclude must be a list")
    found = []
    for item in raw:
        if not isinstance(item, str):
            raise ConfigError(f"{path}: exclude entries must be strings")
        written = item.strip()
        text = written.removeprefix("./").rstrip("/")
        parts = text.split("/")
        if not text or text.startswith("/") or "\\" in text or ".." in parts or "." in parts:
            raise ConfigError(
                f"{path}: exclude entry {item!r} must be a folder name or a path below the "
                "repository root"
            )
        rooted = written.startswith("./") or written.endswith("/")
        found.append(f"./{text}" if rooted and len(parts) == 1 else text)
    return tuple(dict.fromkeys(found))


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
