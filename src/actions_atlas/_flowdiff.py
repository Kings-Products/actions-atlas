"""Compares the workflows of two reads of a repository, job by job.

Only what changes the shape of a run counts: formatting and comments never reach the model, so they
never show up here. Which job fields count, and how each change is worded, is one table.
"""

import json
from bisect import bisect_left
from collections import defaultdict, deque
from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from .model import Model, Workflow, YamlMapping


class ChangeState(StrEnum):
    """What happened to a workflow or a job between the two versions."""

    ADDED = "added"
    CHANGED = "changed"
    REMOVED = "removed"
    UNCHANGED = "unchanged"


@dataclass(frozen=True, slots=True)
class StepDiff:
    """One step of a job whose steps changed, or a run of unchanged steps."""

    state: ChangeState
    labels: tuple[str, ...]
    """What changed (`moved` included); `new` or `removed` for an added or removed step."""
    step: YamlMapping
    """The step as written in the head, or in the base for a removed step."""
    unchanged: int = 0
    """For a run of unchanged steps (state UNCHANGED), how many it stands for; else 0."""


@dataclass(frozen=True, slots=True)
class JobDiff:
    """One job of a changed workflow, as it is drawn."""

    job_id: str
    state: ChangeState
    labels: tuple[str, ...]
    """Short descriptions of what changed; empty unless the job changed."""
    job: YamlMapping
    """The job as written in the head, or in the base for a removed job."""
    steps: tuple[StepDiff, ...] = ()
    """The steps of a changed job whose steps changed, in the head's order; else empty."""


@dataclass(frozen=True, slots=True)
class WorkflowDiff:
    """A workflow that was added, removed or had a job change."""

    key: str
    state: ChangeState
    name: str
    source: str
    on: Any
    """The `on` key of the head, or of the base for a removed workflow."""
    jobs: tuple[JobDiff, ...]
    """Head jobs in file order, then the removed ones."""
    trigger_changed: bool = False
    renamed_from: str | None = None
    """The old file of a workflow whose jobs and triggers did not change but whose file did."""


def _steps_label(old: Any, new: Any) -> str:
    """Word a change of the steps: their count when it differs, else just that they changed."""
    before, after = _count(old), _count(new)
    if before == after:
        return "steps changed"
    return f"{before} step{'' if before == 1 else 's'} -> {after} step{'' if after == 1 else 's'}"


def _count(steps: Any) -> int:
    return len(steps) if isinstance(steps, list) else 0


def _fixed(label: str) -> Callable[[Any, Any], str]:
    return lambda _old, _new: label


# Job key, then the wording of its change. A new field is a new row.
_JOB_FIELDS: tuple[tuple[str, Callable[[Any, Any], str]], ...] = (
    ("name", _fixed("renamed")),
    ("needs", _fixed("needs")),
    ("if", _fixed("condition")),
    ("runs-on", _fixed("runner")),
    ("uses", _fixed("called workflow")),
    ("with", _fixed("with")),
    ("secrets", _fixed("secrets")),
    ("permissions", _fixed("permissions")),
    ("strategy", _fixed("matrix")),
    ("environment", _fixed("environment")),
    ("steps", _steps_label),
)


def _needs_set(value: Any) -> Any:
    """`needs: a` and `needs: [a]` (in any order) are the same dependency."""
    items = value if isinstance(value, list) else [value]
    return sorted(str(item) for item in items) if value is not None else None


def _events(on: Any) -> Any:
    """The `on` key as event -> configuration, whichever of the three forms it was written in."""
    if isinstance(on, str):
        return {on: None}
    if isinstance(on, list):
        return {str(event): None for event in on}
    return on


_NORMAL: dict[str, Callable[[Any], Any]] = {"needs": _needs_set}


def _field(job: YamlMapping, key: str) -> Any:
    return _NORMAL.get(key, lambda value: value)(job.get(key))


def _signature(workflow: Workflow) -> str:
    return json.dumps([_events(workflow.on), workflow.jobs], sort_keys=True, default=str)


def diff_models(base: Model, head: Model) -> list[WorkflowDiff]:
    """Return the workflows that differ between `base` and `head`, ordered by key.

    A workflow only in the head is added, one only in the base is removed, and one in both is
    listed only when at least one of its jobs was added, removed or changed.
    """
    only_old = sorted(base.workflows.keys() - head.workflows.keys())
    by_content: dict[str, list[str]] = {}
    for key in only_old:
        by_content.setdefault(_signature(base.workflows[key]), []).append(key)
    renames = {}
    for key in sorted(head.workflows.keys() - base.workflows.keys()):
        candidates = by_content.get(_signature(head.workflows[key]))
        if candidates:
            renames[key] = candidates.pop(0)
    diffs = []
    for key in sorted(base.workflows.keys() | head.workflows.keys()):
        old, new = base.workflows.get(key), head.workflows.get(key)
        if key in renames.values():
            continue
        if key in renames and new is not None:
            diff = _renamed(key, base.workflows[renames[key]], new)
        else:
            diff = _diff_workflow(key, old, new)
        if diff is not None:
            diffs.append(diff)
    return diffs


def _renamed(key: str, old: Workflow, new: Workflow) -> WorkflowDiff:
    jobs = tuple(_diff_jobs(old.jobs, new.jobs))
    return WorkflowDiff(
        key, ChangeState.CHANGED, new.name or key, new.source, new.on, jobs, False, old.source
    )


def _diff_workflow(key: str, old: Workflow | None, new: Workflow | None) -> WorkflowDiff | None:
    if old is None and new is None:
        return None
    shown = new if new is not None else old
    assert shown is not None
    trigger_changed = False
    if old is None:
        state, jobs = ChangeState.ADDED, _all_jobs(shown, ChangeState.ADDED, "new")
    elif new is None:
        state, jobs = ChangeState.REMOVED, _all_jobs(shown, ChangeState.REMOVED, "removed")
    else:
        jobs = _diff_jobs(old.jobs, new.jobs)
        trigger_changed = _events(old.on) != _events(new.on)
        if not trigger_changed and all(job.state is ChangeState.UNCHANGED for job in jobs):
            return None
        state = ChangeState.CHANGED
    return WorkflowDiff(
        key, state, shown.name or key, shown.source, shown.on, tuple(jobs), trigger_changed
    )


def _all_jobs(workflow: Workflow, state: ChangeState, label: str) -> list[JobDiff]:
    return [JobDiff(job_id, state, (label,), job) for job_id, job in workflow.jobs.items()]


def _diff_jobs(old: dict[str, YamlMapping], new: dict[str, YamlMapping]) -> list[JobDiff]:
    jobs = [
        _diff_job(job_id, old.get(job_id), job) if job_id in old else _added(job_id, job)
        for job_id, job in new.items()
    ]
    jobs += [
        JobDiff(job_id, ChangeState.REMOVED, ("removed",), job)
        for job_id, job in old.items()
        if job_id not in new
    ]
    return jobs


def _added(job_id: str, job: YamlMapping) -> JobDiff:
    return JobDiff(job_id, ChangeState.ADDED, ("new",), job)


def _diff_job(job_id: str, old: YamlMapping | None, new: YamlMapping) -> JobDiff:
    assert old is not None
    labels = tuple(
        label(old.get(key), new.get(key))
        for key, label in _JOB_FIELDS
        if _field(old, key) != _field(new, key)
    )
    state = ChangeState.CHANGED if labels else ChangeState.UNCHANGED
    steps = (
        diff_steps(old.get("steps"), new.get("steps"))
        if old.get("steps") != new.get("steps")
        else ()
    )
    return JobDiff(job_id, state, labels, new, steps)


def _uses_label(old: Any, new: Any) -> str:
    """Word a change of `uses`: the two versions when only the version moved."""
    if (
        isinstance(old, str)
        and isinstance(new, str)
        and old.partition("@")[0] == new.partition("@")[0]
    ):
        return f"version {old.partition('@')[2][:10]} -> {new.partition('@')[2][:10]}"
    return "action"


# Step key, then the wording of its change; keys outside the table read as "settings".
_STEP_FIELDS: tuple[tuple[str, Callable[[Any, Any], str]], ...] = (
    ("name", _fixed("name")),
    ("uses", _uses_label),
    ("with", _fixed("with")),
    ("if", _fixed("condition")),
    ("run", _fixed("script")),
    ("env", _fixed("env")),
)


def _step_kind(step: YamlMapping) -> str:
    return "uses" if "uses" in step else "run" if "run" in step else "other"


def _scalar_key(key: str) -> Callable[[YamlMapping], Any]:
    def read(step: YamlMapping) -> Any:
        value = step.get(key)
        return value if isinstance(value, str | int | float) and value != "" else None

    return read


def _action_key(step: YamlMapping) -> str | None:
    uses = step.get("uses")
    return uses.partition("@")[0] if isinstance(uses, str) else None


# How steps of the two versions are paired, in this order; each pass takes what the earlier left.
_STEP_MATCHERS: tuple[Callable[[YamlMapping], Any], ...] = (
    lambda step: json.dumps(step, sort_keys=True, default=str),
    _scalar_key("id"),
    _scalar_key("name"),
    _action_key,
)


def match_steps(old: list[YamlMapping], new: list[YamlMapping]) -> dict[int, int]:
    """Pair each step of `new` with a step of `old`; returns new index -> old index.

    Passes run in a fixed order: identical step, same `id`, same `name`, same action without its
    version, then by position among what is left (only between steps of the same kind).
    """
    pairs: dict[int, int] = {}
    for key in _STEP_MATCHERS:
        free: dict[Any, deque[int]] = defaultdict(deque)
        taken = set(pairs.values())
        for index, step in enumerate(old):
            if index not in taken and (found := key(step)) is not None:
                free[found].append(index)
        for index, step in enumerate(new):
            found = key(step) if index not in pairs else None
            if found is not None and free[found]:
                pairs[index] = free[found].popleft()
    taken = set(pairs.values())
    left_old = [i for i in range(len(old)) if i not in taken]
    left_new = [i for i in range(len(new)) if i not in pairs]
    for old_index, new_index in zip(left_old, left_new, strict=False):
        if _step_kind(old[old_index]) == _step_kind(new[new_index]):
            pairs[new_index] = old_index
    return pairs


def _in_order(sequence: list[int]) -> set[int]:
    """Return the positions of one longest increasing run of `sequence`."""
    tails: list[int] = []
    tail_at: list[int] = []
    parent = [-1] * len(sequence)
    for position, value in enumerate(sequence):
        slot = bisect_left(tails, value)
        if slot == len(tails):
            tails.append(value)
            tail_at.append(position)
        else:
            tails[slot], tail_at[slot] = value, position
        parent[position] = tail_at[slot - 1] if slot else -1
    keep, position = set(), tail_at[-1] if tail_at else -1
    while position != -1:
        keep.add(position)
        position = parent[position]
    return keep


def _step_labels(old: YamlMapping, new: YamlMapping, moved: bool) -> tuple[str, ...]:
    labels = [
        label(old.get(key), new.get(key))
        for key, label in _STEP_FIELDS
        if _field(old, key) != _field(new, key)
    ]
    known = {key for key, _ in _STEP_FIELDS}
    if any(old.get(k) != new.get(k) for k in (old.keys() | new.keys()) - known):
        labels.append("settings")
    return (*labels, "moved") if moved else tuple(labels)


def diff_steps(old: Any, new: Any) -> tuple[StepDiff, ...]:
    """Compare two `steps` lists; the result follows the new order, runs of unchanged steps merged.

    A removed step sits right after the step that preceded it in the old list.
    """
    before = [s if isinstance(s, dict) else {} for s in old] if isinstance(old, list) else []
    after = [s if isinstance(s, dict) else {} for s in new] if isinstance(new, list) else []
    pairs = match_steps(before, after)
    matched_new = sorted(pairs)
    stable = _in_order([pairs[i] for i in matched_new])
    stable_new = {matched_new[position] for position in stable}
    new_of_old = {old_index: new_index for new_index, old_index in pairs.items()}
    removed_after: dict[int, list[int]] = defaultdict(list)
    anchor = -1
    for index in range(len(before)):
        if index in new_of_old:
            anchor = new_of_old[index]
        else:
            removed_after[anchor].append(index)
    entries = [StepDiff(ChangeState.REMOVED, ("removed",), before[i]) for i in removed_after[-1]]
    for index, step in enumerate(after):
        if index in pairs:
            labels = _step_labels(before[pairs[index]], step, index not in stable_new)
            state = ChangeState.CHANGED if labels else ChangeState.UNCHANGED
            entries.append(StepDiff(state, labels, step, 1 if not labels else 0))
        else:
            entries.append(StepDiff(ChangeState.ADDED, ("new",), step))
        entries += [
            StepDiff(ChangeState.REMOVED, ("removed",), before[i]) for i in removed_after[index]
        ]
    return _merge_unchanged(entries)


def _merge_unchanged(entries: list[StepDiff]) -> tuple[StepDiff, ...]:
    merged: list[StepDiff] = []
    for entry in entries:
        if entry.unchanged and merged and merged[-1].unchanged:
            merged[-1] = StepDiff(
                ChangeState.UNCHANGED, (), merged[-1].step, merged[-1].unchanged + entry.unchanged
            )
        else:
            merged.append(entry)
    return tuple(merged)
