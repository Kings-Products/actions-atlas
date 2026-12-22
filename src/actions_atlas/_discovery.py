"""Finds the action and workflow files of a repository and turns them into model objects."""

import os
import re
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any

from ._comments import leading_comment
from ._references import WORKFLOWS_DIR
from ._yaml import ParseError, jsonable, load_mapping
from .model import (
    Action,
    ActionType,
    RunnerOs,
    Skipped,
    SkippedKind,
    Workflow,
    YamlMapping,
)

EXCLUDED_DIRS = frozenset({".git", "node_modules", "__tests__", "fixtures", "testdata"})
ACTION_FILE_NAMES = ("action.yml", "action.yaml")
ACTION_ROOTS = (("actions",), (".github", "actions"))

_NODE_USING = re.compile(r"node\d*")
_EXPRESSION = "${{"


@dataclass(frozen=True, slots=True)
class Discovery:
    """What was found in a repository folder."""

    actions: dict[str, Action]
    workflows: dict[str, Workflow]
    skipped: list[Skipped]


def discover(root: Path) -> Discovery:
    """Read every action and workflow file below `root`.

    A file that cannot be used does not stop the run: it is reported in `skipped`, actions first.
    Actions and workflows are returned sorted by key.
    """
    actions, skipped_actions = _discover_actions(root)
    workflows, skipped_workflows = _discover_workflows(root)
    return Discovery(
        actions=dict(sorted(actions.items())),
        workflows=dict(sorted(workflows.items())),
        skipped=[*skipped_actions, *skipped_workflows],
    )


def find_action_files(root: Path) -> list[Path]:
    """Return the `action.yml`/`action.yaml` files below `root`, skipping `EXCLUDED_DIRS`.

    When a folder holds both spellings, `action.yml` comes first.
    """
    found = [path for path in _walk(root) if path.name in ACTION_FILE_NAMES]
    return sorted(found, key=lambda path: (path.parent.as_posix(), path.name != "action.yml"))


def find_workflow_files(root: Path) -> list[Path]:
    """Return the YAML files directly inside `.github/workflows`, sorted."""
    folder = root / WORKFLOWS_DIR
    if not folder.is_dir():
        return []
    return sorted(
        path for path in folder.iterdir() if path.is_file() and path.suffix in (".yml", ".yaml")
    )


def action_key(relative_dir: PurePosixPath) -> str:
    """Return the key of an action from the folder that holds its file.

    The key is the path below a top-level `actions/` or `.github/actions/` folder, else the path
    from the repository root (`.` for an action at the root).
    """
    parts = relative_dir.parts
    for prefix in ACTION_ROOTS:
        if parts[: len(prefix)] == prefix and len(parts) > len(prefix):
            return "/".join(parts[len(prefix) :])
    return relative_dir.as_posix()


def action_type(using: str) -> ActionType:
    """Classify an action by its `runs.using` value (`node12`, `node20`, ... are all `node`)."""
    if using == ActionType.COMPOSITE:
        return ActionType.COMPOSITE
    if using == ActionType.DOCKER:
        return ActionType.DOCKER
    return ActionType.NODE if _NODE_USING.fullmatch(using) else ActionType.UNKNOWN


def build_action(data: dict[Any, Any], source: str) -> Action:
    """Build an `Action` from the parsed `action.yml`.

    Args:
        data: The parsed file.
        source: Path of the file from the repository root.

    Raises:
        ParseError: `runs.using` is missing or empty.
    """
    runs = data.get("runs")
    using = runs.get("using") if isinstance(runs, dict) else None
    if not isinstance(using, str) or not using.strip():
        raise ParseError("missing runs.using")
    using = using.strip()
    data = jsonable(data)
    return Action(
        name=_text(data.get("name")),
        description=_text(data.get("description")),
        inputs=_specs(data.get("inputs")),
        outputs=_specs(data.get("outputs")),
        runs=data["runs"],
        type=action_type(using),
        using=using,
        source=source,
    )


def build_workflow(data: dict[Any, Any], text: str, source: str) -> Workflow:
    """Build a `Workflow` from the parsed file and its raw text.

    Args:
        data: The parsed file.
        text: The raw file content, where the leading comment is read from.
        source: Path of the file from the repository root.
    """
    # YAML 1.1 reads the key `on` as the boolean True.
    on = jsonable(data["on"] if "on" in data else data.get(True))
    data = jsonable(data)
    jobs = _build_jobs(data.get("jobs"))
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


def trigger_names(on: Any) -> list[str]:
    """List the event names of an `on` key given as a string, a list or a mapping."""
    if isinstance(on, str):
        return [on]
    if isinstance(on, list):
        return [str(item) for item in on]
    return list(on) if isinstance(on, dict) else []


def runner_os(job: YamlMapping) -> RunnerOs:
    """Infer the operating system of a job from its `runs-on` labels.

    A job that calls a reusable workflow, or declares no runner, has no system of its own. The
    first label that names Windows, macOS or Linux wins.
    """
    if "uses" in job:
        return RunnerOs.NONE
    declared = job.get("runs-on")
    labels = _runner_labels(declared)
    if not labels:
        return RunnerOs.NONE if declared is None else RunnerOs.UNKNOWN
    if any(_EXPRESSION in label for label in labels):
        return RunnerOs.EXPRESSION
    for label in labels:
        if "windows" in label:
            return RunnerOs.WINDOWS
        if "macos" in label:
            return RunnerOs.MACOS
        if "ubuntu" in label or "linux" in label:
            return RunnerOs.LINUX
    return RunnerOs.UNKNOWN


def _discover_actions(root: Path) -> tuple[dict[str, Action], list[Skipped]]:
    """Read the action files; two files that map to one key are both kept when they can be."""
    actions: dict[str, Action] = {}
    skipped: list[Skipped] = []
    for path in find_action_files(root):
        source = path.relative_to(root).as_posix()
        folder = PurePosixPath(source).parent
        try:
            data, _ = load_mapping(path)
            action = build_action(data, source)
            actions[_free_key(actions, action_key(folder), folder, source)] = action
        except ParseError as error:
            skipped.append(Skipped(source, SkippedKind.ACTION, str(error)))
    return actions, skipped


def _free_key(actions: dict[str, Action], key: str, folder: PurePosixPath, source: str) -> str:
    """Return the key an action can be stored under.

    When the key is taken by an action of another folder (`actions/a` and `.github/actions/a`),
    the later one is stored under its full folder path.

    Raises:
        ParseError: The key is taken by the other spelling of the same folder's file.
    """
    taken = actions.get(key)
    if taken is None:
        return key
    if PurePosixPath(taken.source).parent == folder:
        raise ParseError(f"same folder as {taken.source}")
    return folder.as_posix()


def _discover_workflows(root: Path) -> tuple[dict[str, Workflow], list[Skipped]]:
    """Read the workflow files, keyed by file name without extension."""
    workflows: dict[str, Workflow] = {}
    skipped: list[Skipped] = []
    for path in find_workflow_files(root):
        source = path.relative_to(root).as_posix()
        try:
            if path.stem in workflows:
                raise ParseError(f"same key as {workflows[path.stem].source}")
            data, text = load_mapping(path)
            workflows[path.stem] = build_workflow(data, text, source)
        except ParseError as error:
            skipped.append(Skipped(source, SkippedKind.WORKFLOW, str(error)))
    return workflows, skipped


def _walk(root: Path) -> Iterator[Path]:
    """Yield every file below `root` in sorted order, without entering `EXCLUDED_DIRS`."""
    for current, dirs, files in os.walk(root):
        dirs[:] = sorted(name for name in dirs if name not in EXCLUDED_DIRS)
        for name in sorted(files):
            yield Path(current, name)


def _text(value: Any) -> str | None:
    """Return a stripped string, or None for anything else."""
    return value.strip() if isinstance(value, str) else None


def _specs(value: Any) -> YamlMapping:
    """Return the inputs or outputs of an action; an entry that is not a mapping becomes empty."""
    if not isinstance(value, dict):
        return {}
    return {name: spec if isinstance(spec, dict) else {} for name, spec in value.items()}


def _build_jobs(raw_jobs: Any) -> dict[str, YamlMapping]:
    """Copy each job as written and add its operating system under `os`."""
    if not isinstance(raw_jobs, dict):
        return {}
    jobs = {}
    for job_id, raw in raw_jobs.items():
        job = raw if isinstance(raw, dict) else {}
        jobs[job_id] = {**job, "os": runner_os(job)}
    return jobs


def _runner_labels(declared: Any) -> list[str]:
    """List the lower-cased `runs-on` labels of a job, whatever form the key takes."""
    runs_on = declared.get("labels") if isinstance(declared, dict) else declared
    labels = runs_on if isinstance(runs_on, list) else [runs_on]
    return [str(label).lower() for label in labels if label is not None]
