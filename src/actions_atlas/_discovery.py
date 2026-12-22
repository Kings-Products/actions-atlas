"""Finds the action and workflow files of a repository and turns them into model objects."""

import os
import re
from collections import Counter
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any

from ._comments import is_marked_repository, leading_comment
from ._references import WORKFLOWS_DIR
from ._yaml import ParseError, jsonable, load_mapping, parse_mapping
from .model import (
    Action,
    ActionType,
    RunnerOs,
    Skipped,
    SkippedKind,
    Workflow,
    WorkflowScope,
    YamlMapping,
)

EXCLUDED_DIRS: tuple[str, ...] = ("node_modules", "__tests__", "fixtures", "testdata")
"""Folders left out of the scan unless the config lists others."""
ALWAYS_EXCLUDED = ".git"
ACTION_FILE_NAMES = ("action.yml", "action.yaml")
ACTION_ROOTS = (("actions",), (".github", "actions"))
WORKFLOW_SUFFIXES = (".yml", ".yaml")

_NODE_USING = re.compile(r"node\d*")
_EXPRESSION = "${{"


@dataclass(frozen=True, slots=True)
class Discovery:
    """What was found in a repository folder."""

    actions: dict[str, Action]
    workflows: dict[str, Workflow]
    skipped: list[Skipped]


def discover(root: Path, exclude: Sequence[str] = EXCLUDED_DIRS) -> Discovery:
    """Read every action and workflow file below `root`.

    A file that cannot be used does not stop the run: it is reported in `skipped`, actions first.
    Actions and workflows are returned sorted by key.

    Args:
        root: The repository folder.
        exclude: Folders to leave out when looking for actions: a name without a slash matches a
            folder of that name at any depth, anything else (`./name` too) is a path
            from `root`. `.git` is always left out.
    """
    actions, skipped_actions = _discover_actions(root, exclude)
    workflows, skipped_workflows = _discover_workflows(root)
    return Discovery(
        actions=dict(sorted(actions.items())),
        workflows=dict(sorted(workflows.items())),
        skipped=[*skipped_actions, *skipped_workflows],
    )


def find_action_files(root: Path, exclude: Sequence[str] = EXCLUDED_DIRS) -> list[Path]:
    """Return the `action.yml`/`action.yaml` files below `root`, skipping the excluded folders.

    When a folder holds both spellings, `action.yml` comes first.
    """
    found = [path for path in _walk(root, exclude) if path.name in ACTION_FILE_NAMES]
    return sorted(found, key=lambda path: (path.parent.as_posix(), path.name != "action.yml"))


def find_workflow_files(root: Path) -> list[Path]:
    """Return the YAML files directly inside `.github/workflows`, sorted.

    When both spellings of a name exist, the `.yml` file comes first.
    """
    folder = root / WORKFLOWS_DIR
    if not folder.is_dir():
        return []
    found = [
        path for path in folder.iterdir() if path.is_file() and path.suffix in WORKFLOW_SUFFIXES
    ]
    return sorted(found, key=lambda path: (path.stem, path.suffix != ".yml"))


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
        text: The raw file content, where the leading comments are read from.
        source: Path of the file from the repository root.
    """
    data = jsonable(data)
    on = data.get("on")
    jobs = _job_mappings(data.get("jobs"))
    job_os = {job_id: runner_os(job) for job_id, job in jobs.items()}
    triggers = trigger_names(on)
    reusable = "workflow_call" in triggers
    shared = reusable and not is_marked_repository(text)
    return Workflow(
        name=_text(data.get("name")),
        on=on,
        triggers=triggers,
        reusable=reusable,
        scope=WorkflowScope.SHARED if shared else WorkflowScope.REPOSITORY,
        os=list(dict.fromkeys(job_os.values())),
        permissions=data.get("permissions"),
        concurrency=data.get("concurrency"),
        jobs=jobs,
        job_os=job_os,
        source=source,
        leading_comment=leading_comment(text),
        env=data.get("env") if isinstance(data.get("env"), dict) else {},
        settings={k: v for k, v in data.items() if k not in ("name", "on", "jobs")},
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

    A job that declares no runner (such as one that calls a reusable workflow) has no system of its
    own. The first label that names Windows, macOS or Linux wins.
    """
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


def _discover_actions(
    root: Path, exclude: Sequence[str]
) -> tuple[dict[str, Action], list[Skipped]]:
    """Read the action files and give each action a key."""
    found: dict[PurePosixPath, Action] = {}
    skipped: list[Skipped] = []
    claimed: dict[PurePosixPath, str] = {}
    for path in find_action_files(root, exclude):
        source = path.relative_to(root).as_posix()
        folder = PurePosixPath(source).parent
        try:
            if folder in claimed:
                raise ParseError(f"same folder as {claimed[folder]}")
            claimed[folder] = source
            found[folder] = _read_action(path, source)
        except ParseError as error:
            skipped.append(Skipped(source, SkippedKind.ACTION, str(error)))
    actions, collided = _assign_keys(found)
    return actions, skipped + collided


def _read_action(path: Path, source: str) -> Action:
    """Parse one action file; anything unexpected is reported as a `ParseError`."""
    try:
        data, _ = load_mapping(path)
        return build_action(data, source)
    except ParseError:
        raise
    except Exception as error:
        raise ParseError(_unexpected(error)) from error


def _assign_keys(found: dict[PurePosixPath, Action]) -> tuple[dict[str, Action], list[Skipped]]:
    """Key each action by its short key, or by its folder path when another shares the short key.

    The result does not depend on the order the files were found in. An action whose key is still
    taken, after that, is reported as skipped.
    """
    short = {folder: action_key(folder) for folder in found}
    shared = {key for key, count in Counter(short.values()).items() if count > 1}
    actions: dict[str, Action] = {}
    skipped: list[Skipped] = []
    for folder in sorted(found, key=PurePosixPath.as_posix):
        key = folder.as_posix() if short[folder] in shared else short[folder]
        action = found[folder]
        if key in actions:
            reason = f"key {key} is already used by {actions[key].source}"
            skipped.append(Skipped(action.source, SkippedKind.ACTION, reason))
        else:
            actions[key] = action
    return actions, skipped


def _discover_workflows(root: Path) -> tuple[dict[str, Workflow], list[Skipped]]:
    """Read the workflow files, keyed by file name without extension."""
    workflows: dict[str, Workflow] = {}
    skipped: list[Skipped] = []
    claimed: dict[str, str] = {}
    for path in find_workflow_files(root):
        source = path.relative_to(root).as_posix()
        try:
            if path.stem in claimed:
                raise ParseError(f"same key as {claimed[path.stem]}")
            claimed[path.stem] = source
            workflows[path.stem] = _read_workflow(path, source)
        except ParseError as error:
            skipped.append(Skipped(source, SkippedKind.WORKFLOW, str(error)))
    return workflows, skipped


def _read_workflow(path: Path, source: str) -> Workflow:
    """Parse one workflow file; anything unexpected is reported as a `ParseError`."""
    try:
        content = path.read_bytes()
    except OSError as error:
        raise ParseError(f"unreadable: {error}") from error
    return parse_workflow(content, source)


def parse_workflow(content: bytes, source: str) -> Workflow:
    """Parse the bytes of one workflow file; anything unexpected is reported as a `ParseError`."""
    try:
        data, text = parse_mapping(content)
        return build_workflow(data, text, source)
    except ParseError:
        raise
    except Exception as error:
        raise ParseError(_unexpected(error)) from error


def _unexpected(error: Exception) -> str:
    """Describe an error nobody planned for, as the reason of a skipped file."""
    return f"unexpected {type(error).__name__}: {error}"


def _walk(root: Path, exclude: Sequence[str]) -> Iterator[Path]:
    """Yield every file below `root` in sorted order, without entering the excluded folders."""
    names = {entry for entry in exclude if "/" not in entry} | {ALWAYS_EXCLUDED}
    paths = {entry.removeprefix("./") for entry in exclude if "/" in entry}
    for current, dirs, files in os.walk(root):
        here = os.path.relpath(current, root).replace(os.sep, "/")
        prefix = "" if here == "." else f"{here}/"
        dirs[:] = sorted(
            name for name in dirs if name not in names and f"{prefix}{name}" not in paths
        )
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


def _job_mappings(raw_jobs: Any) -> dict[str, YamlMapping]:
    """Return the jobs as written; one that is not a mapping becomes an empty job."""
    if not isinstance(raw_jobs, dict):
        return {}
    return {job_id: raw if isinstance(raw, dict) else {} for job_id, raw in raw_jobs.items()}


def _runner_labels(declared: Any) -> list[str]:
    """List the lower-cased `runs-on` labels of a job, whatever form the key takes."""
    runs_on = declared.get("labels") if isinstance(declared, dict) else declared
    labels = runs_on if isinstance(runs_on, list) else [runs_on]
    return [str(label).lower() for label in labels if label is not None]
