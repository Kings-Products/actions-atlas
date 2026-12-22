"""Finds the action and workflow files of a repository and turns them into model objects."""

from __future__ import annotations

import datetime
import os
import re
from collections.abc import Iterator
from pathlib import Path, PurePosixPath
from typing import Any

import yaml

from actions_atlas.model import Action, Skipped, Workflow
from actions_atlas.references import WORKFLOWS_DIR

EXCLUDED_DIRS = frozenset({".git", "node_modules", "__tests__", "fixtures", "testdata"})
ACTION_FILE_NAMES = ("action.yml", "action.yaml")
ACTION_ROOTS = (("actions",), (".github", "actions"))
RUNNER_OS = ("linux", "windows", "macos", "expression", "none", "unknown")

_Loader = getattr(yaml, "CSafeLoader", yaml.SafeLoader)
_DECORATION = re.compile(r"^[^\w]*$")
_BOILERPLATE = re.compile(
    r"copyright|licensed (to|under)|spdx-license|apache\.org/licenses|without warranties"
    r"|generated (file|automatically)|do not edit|^authors?:",
    re.I,
)
_DIRECTIVE = re.compile(r"^(yaml-language-server|yamllint|zizmor|shellcheck|vim|-\*-)", re.I)


class ParseError(Exception):
    """A file that cannot be used; the message is the reason reported in `skipped`."""


def jsonable(value: Any) -> Any:
    """Make a parsed YAML tree JSON-safe: string keys, ISO dates, no YAML-only types."""
    if isinstance(value, dict):
        return {_key(k): jsonable(v) for k, v in value.items()}
    if isinstance(value, list | tuple | set):
        return [jsonable(v) for v in value]
    if isinstance(value, datetime.date | datetime.datetime):
        return value.isoformat()
    if value is None or isinstance(value, str | int | float | bool):
        return value
    return str(value)


def _key(key: Any) -> str:
    if isinstance(key, bool):
        return "true" if key else "false"
    return key if isinstance(key, str) else str(key)


def load_mapping(path: Path) -> tuple[dict[Any, Any], str]:
    """Parse a YAML file whose root must be a mapping; returns it with the raw text."""
    try:
        text = path.read_bytes().decode("utf-8-sig", errors="replace")
        data = yaml.load(text, Loader=_Loader)
    except yaml.YAMLError as error:
        detail = str(error).strip().splitlines()[0] if str(error).strip() else type(error).__name__
        raise ParseError(f"invalid YAML: {detail}") from error
    except (OSError, RecursionError, ValueError) as error:
        raise ParseError(f"unreadable: {error}") from error
    if not isinstance(data, dict):
        raise ParseError("not a YAML mapping")
    return data, text


def _walk(root: Path) -> Iterator[Path]:
    for current, dirs, files in os.walk(root):
        dirs[:] = sorted(d for d in dirs if d not in EXCLUDED_DIRS)
        for name in sorted(files):
            yield Path(current, name)


def find_action_files(root: Path) -> list[Path]:
    found = [p for p in _walk(root) if p.name in ACTION_FILE_NAMES]
    return sorted(found, key=lambda p: (p.parent.as_posix(), p.name != "action.yml"))


def find_workflow_files(root: Path) -> list[Path]:
    folder = root / WORKFLOWS_DIR
    if not folder.is_dir():
        return []
    return sorted(p for p in folder.iterdir() if p.is_file() and p.suffix in (".yml", ".yaml"))


def action_key(relative_dir: PurePosixPath) -> str:
    """Directory below the actions root, or the path from the repository root."""
    parts = relative_dir.parts
    for prefix in ACTION_ROOTS:
        if parts[: len(prefix)] == prefix and len(parts) > len(prefix):
            return "/".join(parts[len(prefix) :])
    return relative_dir.as_posix()


def action_type(using: str) -> str:
    if using in ("composite", "docker"):
        return using
    return "node" if re.fullmatch(r"node\d*", using) else "unknown"


def build_action(data: dict[Any, Any], source: str) -> Action:
    runs = data.get("runs")
    using = runs.get("using") if isinstance(runs, dict) else None
    if not isinstance(using, str) or not using.strip():
        raise ParseError("missing runs.using")
    data = jsonable(data)
    return Action(
        name=_text(data.get("name")),
        description=_text(data.get("description")),
        inputs=_specs(data.get("inputs")),
        outputs=_specs(data.get("outputs")),
        runs=data["runs"],
        type=action_type(using.strip()),
        using=using.strip(),
        source=source,
    )


def _text(value: Any) -> str | None:
    return value.strip() if isinstance(value, str) else None


def _specs(value: Any) -> dict[str, Any]:
    if not isinstance(value, dict):
        return {}
    return {name: spec if isinstance(spec, dict) else {} for name, spec in value.items()}


def leading_comment(text: str) -> str | None:
    """The `#` block before the first key, else the one right after a leading `name:`."""
    lines = text.splitlines()
    found, stopped = _comment_block(lines, 0)
    if found or stopped is None or not lines[stopped].startswith("name:"):
        return found
    return _comment_block(lines, stopped + 1)[0]


def _comment_block(lines: list[str], start: int) -> tuple[str | None, int | None]:
    paragraphs: list[list[str]] = [[]]
    for index in range(start, len(lines)):
        line = lines[index].rstrip()
        if line.startswith("#"):
            body = line.lstrip("#").strip()
            if not body or _DECORATION.match(body):
                paragraphs.append([])
            elif not _DIRECTIVE.match(body):
                paragraphs[-1].append(body)
        elif line and line != "---":
            return _join(paragraphs), index
    return _join(paragraphs), None


def _join(paragraphs: list[list[str]]) -> str | None:
    texts = (" ".join(p) for p in paragraphs if p)
    text = "\n\n".join(t for t in texts if not _BOILERPLATE.search(t))
    return text or None


def trigger_names(on: Any) -> list[str]:
    if isinstance(on, str):
        return [on]
    if isinstance(on, list):
        return [str(item) for item in on]
    return list(on) if isinstance(on, dict) else []


def runner_os(job: dict[str, Any]) -> str:
    if "uses" in job:
        return "none"
    declared = job.get("runs-on")
    runs_on = declared.get("labels") if isinstance(declared, dict) else declared
    labels = runs_on if isinstance(runs_on, list) else [runs_on]
    texts = [str(label).lower() for label in labels if label is not None]
    if not texts:
        return "none" if declared is None else "unknown"
    if any("${{" in text for text in texts):
        return "expression"
    for text in texts:
        if "windows" in text:
            return "windows"
        if "macos" in text:
            return "macos"
        if "ubuntu" in text or "linux" in text:
            return "linux"
    return "unknown"


def build_workflow(data: dict[Any, Any], text: str, source: str) -> Workflow:
    # YAML 1.1 reads the key `on` as the boolean True.
    on = jsonable(data["on"] if "on" in data else data.get(True))
    data = jsonable(data)
    raw_jobs = data.get("jobs")
    jobs: dict[str, Any] = {}
    for job_id, job in (raw_jobs if isinstance(raw_jobs, dict) else {}).items():
        job = job if isinstance(job, dict) else {}
        jobs[job_id] = {**job, "os": runner_os(job)}
    triggers = trigger_names(on)
    return Workflow(
        name=_text(data.get("name")),
        on=on,
        triggers=triggers,
        reusable="workflow_call" in triggers,
        os=list(dict.fromkeys(job["os"] for job in jobs.values())),
        permissions=data.get("permissions"),
        concurrency=data.get("concurrency"),
        jobs=jobs,
        source=source,
        leading_comment=leading_comment(text),
    )


def discover(root: Path) -> tuple[dict[str, Action], dict[str, Workflow], list[Skipped]]:
    actions: dict[str, Action] = {}
    workflows: dict[str, Workflow] = {}
    skipped: list[Skipped] = []

    for path in find_action_files(root):
        source = path.relative_to(root).as_posix()
        key = action_key(PurePosixPath(source).parent)
        try:
            data, _ = load_mapping(path)
            action = build_action(data, source)
            if key in actions:
                if PurePosixPath(actions[key].source).parent == PurePosixPath(source).parent:
                    raise ParseError(f"same folder as {actions[key].source}")
                key = PurePosixPath(source).parent.as_posix()
            actions[key] = action
        except ParseError as error:
            skipped.append(Skipped(source, "action", str(error)))

    for path in find_workflow_files(root):
        source = path.relative_to(root).as_posix()
        try:
            if path.stem in workflows:
                raise ParseError(f"same key as {workflows[path.stem].source}")
            data, text = load_mapping(path)
            workflows[path.stem] = build_workflow(data, text, source)
        except ParseError as error:
            skipped.append(Skipped(source, "workflow", str(error)))

    return dict(sorted(actions.items())), dict(sorted(workflows.items())), skipped
