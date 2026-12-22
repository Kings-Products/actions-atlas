"""How a name written in a workflow is read: through job outputs, the job's matrix and `env`.

A name such as `bin-${{ matrix.os }}` stands for several names when the matrix lists its values
literally, and `${{ needs.<job>.outputs.<x> }}` for the text that job output holds. A value that is
only known when the workflow runs is never guessed: the name is left as written.
"""

import itertools
import json
import math
import re
from collections.abc import Mapping
from typing import Any

from ._artifact_names import has_expression
from .model import Workflow, YamlMapping

# Names inside `${{ }}` are case-insensitive, like the properties of every context.
PROPERTY = r"(?:\.([\w-]+)|\[\s*['\"]([\w-]+)['\"]\s*\])"
NEEDS_OUTPUT = re.compile(rf"\$\{{\{{\s*needs{PROPERTY}\.outputs{PROPERTY}\s*\}}\}}", re.I)
MATRIX_REFERENCE = re.compile(rf"\$\{{\{{\s*matrix{PROPERTY}\s*\}}\}}", re.I)
_ENV_REFERENCE = re.compile(rf"\$\{{\{{\s*env{PROPERTY}\s*\}}\}}", re.I)
MAX_MATRIX_NAMES = 64
OPAQUE = "\u2063"
"""Invisible mark after `${{` on an expression of a called workflow that only it can read."""
_MARKED = re.compile(r"\$\{\{\u2063")
_UNMARKED = re.compile(r"\$\{\{(?!\u2063)(.*?)\}\}", re.DOTALL)
_OWN_CONTEXT = re.compile(
    r"(?<![\w.-])(?:matrix|needs|steps|env|strategy|job|runner)\b|github\.(?:job|action)", re.I
)


def property_name(found: re.Match[str], first_group: int) -> str:
    """Return the lower-cased name of a `PROPERTY` match that starts at `first_group`."""
    return (found.group(first_group) or found.group(first_group + 1)).lower()


def to_str(value: Any) -> str:
    """Spell a YAML scalar the way GitHub expressions do: no value is empty, booleans lower-case."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


def mapping(value: Any) -> Mapping[Any, Any]:
    """Return the value if it is a mapping, else an empty one."""
    return value if isinstance(value, dict) else {}


def through_output(workflow: Workflow, name: str) -> str:
    """Replace a name that is `${{ needs.<job>.outputs.<x> }}` by what that job output holds.

    A job that publishes the name of its artifact as an output usually writes the same expression
    in both places, which is the only way to tell two such names apart. A name that cannot be
    followed is returned as written.
    """
    found = NEEDS_OUTPUT.fullmatch(name.strip())
    if not found:
        return name
    wanted = (property_name(found, 1), property_name(found, 3))
    for job_id, job in workflow.jobs.items():
        for output, text in mapping(job.get("outputs")).items():
            if (job_id.lower(), str(output).lower()) == wanted and isinstance(text, str):
                return text.strip() or name
    return name


def scope_names(workflow: Workflow, job_id: str, name: str) -> list[str]:
    """Spell a name of one job of a workflow so that it can be read outside that workflow.

    The outputs, the matrix and the `env` it names are those of this workflow, not of the one that
    calls it, so they are resolved here; what cannot be is left as written.
    """
    job = workflow.jobs.get(job_id, {})
    names = Matrix(job).names(through_output(workflow, name))
    env = {} if _sets_env(job) else _env_values(workflow, job)

    def fill(found: re.Match[str]) -> str:
        return env.get(property_name(found, 1), found.group(0))

    return [_ENV_REFERENCE.sub(fill, text) for text in names]


def readable(name: str) -> str:
    """Remove the marks `make_opaque` put after `${{`; a mark anywhere else is part of the name."""
    return _MARKED.sub("${{", name)


def make_opaque(name: str) -> str:
    """Mark the expressions of a called workflow's name that refer to its own jobs and steps.

    Outside that workflow they stand for something no caller can read, so no expansion touches
    them and they match only as a guess. `inputs`, `vars` and the run's `github` context mean the
    same on both sides and stay as they are.
    """
    return _UNMARKED.sub(
        lambda found: (
            f"${{{{{OPAQUE}{found.group(1)}}}}}"
            if _OWN_CONTEXT.search(found.group(1))
            else found.group(0)
        ),
        name,
    )


def _env_values(workflow: Workflow, job: YamlMapping) -> dict[str, str]:
    """Return the plain `env` values a job sees; a key that is not plain hides the workflow's."""
    job_env = mapping(job.get("env"))
    hidden = {str(key).lower() for key in job_env}
    inherited = {key: text for key, text in _literals(workflow.env).items() if key not in hidden}
    return {**inherited, **_literals(job_env)}


def _sets_env(job: YamlMapping) -> bool:
    """Tell whether a step of the job writes to `GITHUB_ENV`, which changes `env` from then on."""
    steps = job.get("steps")
    return any(
        isinstance(step, dict) and "GITHUB_ENV" in to_str(step.get("run"))
        for step in (steps if isinstance(steps, list) else [])
    )


def _literals(value: Any) -> dict[str, str]:
    """Return the entries of a mapping whose values are plain text, by lower-cased key."""
    return {
        str(key).lower(): to_str(item) for key, item in mapping(value).items() if _is_literal(item)
    }


def _is_literal(value: Any) -> bool:
    """Tell whether a value is plain text, a number, a boolean or null."""
    if isinstance(value, str):
        return not has_expression(value)
    return value is None or isinstance(value, bool | int | float)


class Matrix:
    """The `strategy.matrix` of a job, read for the names its values can give.

    A key, an `include` row or an `exclude` entry that holds an expression or a value that is not
    text is unknown; an unknown key or `include` row makes every name that needs it unknown, and an
    unknown `exclude` entry is ignored. Keys are lower-cased.
    """

    def __init__(self, job: YamlMapping) -> None:
        strategy = job.get("strategy")
        raw = strategy.get("matrix") if isinstance(strategy, dict) else None
        self._keys: dict[str, list[str] | None] = {}
        self._text: dict[str, str] = {}
        self._include: list[dict[str, str | None]] | None = []
        self._exclude: list[dict[str, str]] = []
        adjusting: list[Any] = []
        for key, value in (raw if isinstance(raw, dict) else {}).items():
            name = str(key).lower()
            if name in ("include", "exclude"):
                adjusting.append((name, value))
                continue
            items = value if isinstance(value, list) else [value]
            self._text[name] = json.dumps(value, sort_keys=True, default=str)
            self._keys[name] = (
                [to_str(item) for item in items] if all(map(_is_literal, items)) else None
            )
        self._adjust = json.dumps(adjusting, sort_keys=True, default=str)
        for name, value in adjusting:
            if name == "exclude":
                rows = map(_row, _list(value))
                self._exclude += [
                    {key: text for key, text in row.items() if text is not None}
                    for row in rows
                    if row and None not in row.values()
                ]
            elif not isinstance(value, list):
                self._include = None
            elif self._include is not None:
                rows = [_row(item) for item in value]
                self._include = None if None in rows else [row for row in rows if row is not None]

    def shares(self, key: str, other: "Matrix") -> bool:
        """Tell whether `key` is defined in the same way, and adjusted in the same way, in both."""
        return (
            key in self._text
            and self._text[key] == other._text.get(key)
            and (self._adjust == other._adjust)
        )

    def names(self, name: str) -> list[str]:
        """Return the names `name` stands for, each once; the name itself when they are unknown.

        A combination is a choice of one value for each key the name uses; `exclude` removes it,
        and each `include` row adds its values to the combinations it agrees with, or is one more
        combination when it agrees with none. At most `MAX_MATRIX_NAMES` combinations are read.
        """
        keys = sorted({property_name(found, 1) for found in MATRIX_REFERENCE.finditer(name)})
        combinations = self._combinations(keys) if keys else None
        if not combinations:
            return [name]
        return list(dict.fromkeys(_fill(name, row) for row in combinations))

    def _combinations(self, keys: list[str]) -> list[dict[str, str]] | None:
        """Return the value each key of a name takes in every combination, None when unknown.

        A key that `include` or `exclude` names without the name using it would need the whole
        matrix to be read, which is not attempted.
        """
        used = [key for key in keys if key in self._keys]
        if self._include is None or self._adjusts_other_key(used):
            return None
        lists = [self._keys[key] for key in used]
        if any(values is None for values in lists):
            return None
        if math.prod(len(values or []) for values in lists) > MAX_MATRIX_NAMES:
            return None
        if any(row[key] is None for row in self._include for key in row.keys() & {*keys}):
            return None
        rows = self._unexcluded(
            [dict(zip(used, picked, strict=True)) for picked in itertools.product(*lists)]
        )
        added = self._included(rows, used)
        return self._projected(keys, [*rows, *added])

    def _adjusts_other_key(self, used: list[str]) -> bool:
        """Tell whether an include row or an exclude entry names a matrix key that is not used."""
        rows = [*(self._include or []), *self._exclude]
        return any(key in self._keys and key not in used for row in rows for key in row)

    def _unexcluded(self, rows: list[dict[str, str]]) -> list[dict[str, str]]:
        """Drop the combinations an exclude entry matches; a matrix with no keys has none."""
        if not self._keys:
            return []
        return [
            row for row in rows if not any(entry.items() <= row.items() for entry in self._exclude)
        ]

    def _included(self, rows: list[dict[str, str]], used: list[str]) -> list[dict[str, str]]:
        """Extend the combinations each include row agrees with; return the rows agreeing with none.

        A row agrees with a combination when it gives the same value to every matrix key; it adds
        only the keys the matrix lacks. A row that agrees with none is one more combination.
        """
        added = []
        for row in self._include or []:
            agreeing = [
                found for found in rows if all(found[key] == row[key] for key in used if key in row)
            ]
            for found in agreeing:
                found.update({key: text for key, text in row.items() if key not in self._keys})
            if not agreeing:
                added.append({key: text for key, text in row.items() if text is not None})
        return added

    @staticmethod
    def _projected(keys: list[str], rows: list[dict[str, str]]) -> list[dict[str, str]] | None:
        """Keep the keys a name uses, each combination once; None if one lacks a key or too many."""
        projected = [{key: row[key] for key in keys if key in row} for row in rows]
        if any(len(row) < len(keys) for row in projected):
            return None
        unique = list({tuple(row.items()): row for row in projected}.values())
        return unique if len(unique) <= MAX_MATRIX_NAMES else None


def _fill(name: str, row: Mapping[str, str]) -> str:
    """Replace each `${{ matrix.<k> }}` of a name by the value the row gives k."""
    return MATRIX_REFERENCE.sub(lambda found: row[property_name(found, 1)], name)


def _list(value: Any) -> list[Any]:
    """Return the value if it is a list, else an empty one."""
    return value if isinstance(value, list) else []


def _row(value: Any) -> dict[str, str | None] | None:
    """Return an `include` or `exclude` entry with lower-cased keys, None if it is not a mapping.

    A value that is not plain text is None: it only matters to a name that uses its key.
    """
    if not isinstance(value, dict):
        return None
    return {
        str(key).lower(): to_str(item) if _is_literal(item) else None for key, item in value.items()
    }
