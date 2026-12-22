"""Compares the workflows of two reads of a repository, job by job.

Only what changes the shape of a run counts: formatting and comments never reach the model, so they
never show up here. Which job fields count, and how each change is worded, is one table.
"""

import hashlib
import re
from bisect import bisect_left
from collections import defaultdict, deque
from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum
from pathlib import PurePosixPath
from typing import Any

from ._flowfiles import Side
from ._references import WORKFLOWS_DIR
from .model import Workflow, YamlMapping


class ChangeState(StrEnum):
    """What happened to a workflow or a job between the two versions."""

    ADDED = "added"
    CHANGED = "changed"
    REMOVED = "removed"
    UNCHANGED = "unchanged"
    UNREADABLE = "unreadable"
    """A workflow file that could not be read on one of the sides, so nothing can be compared."""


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
    """The old file of a workflow whose file name changed."""
    settings_changed: tuple[str, ...] = ()
    """Plain words for the workflow-level keys that changed (`permissions`, `env`, ...)."""
    note: str = ""
    """For an unreadable workflow: why, per side."""


MAX_REF_WIDTH = 60
_LONG_TEXT = 64
MAX_LCS_CELLS = 250_000
"""Largest table the identical-step pairing may fill; beyond it the pairing is greedy."""
_SHA = re.compile(r"[0-9a-f]{40}")


def _digest(value: Any) -> bytes:
    """A fingerprint of a value that tells `true` from `1` and `1` from `"1"`, in constant space.

    The value is walked, never rendered, and a long string is hashed once however many times an
    alias repeats it: the walk is bounded by the number of values, which the YAML reader already
    caps (`MAX_NODES`), and its memory by the nesting depth.
    """
    hasher = hashlib.sha256()
    texts: dict[str, bytes] = {}

    def feed(item: Any) -> None:
        if isinstance(item, bool | int | float):
            hasher.update(f"{type(item).__name__}:{item!r};".encode())
        elif item is None:
            hasher.update(b"n;")
        elif isinstance(item, str):
            if len(item) > _LONG_TEXT:
                if item not in texts:
                    texts[item] = _text_digest(item)
                hasher.update(b"L" + texts[item])
            else:
                hasher.update(f"s{len(item)}:".encode() + item.encode("utf-8", "surrogatepass"))
        elif isinstance(item, dict):
            hasher.update(b"{")
            for key in sorted(item, key=str):
                feed(str(key))
                feed(item[key])
            hasher.update(b"}")
        elif isinstance(item, list):
            hasher.update(b"[")
            for element in item:
                feed(element)
            hasher.update(b"]")
        else:
            hasher.update(f"o{item}".encode())

    feed(value)
    return hasher.digest()


def _text_digest(text: str) -> bytes:
    return hashlib.sha256(text.encode("utf-8", "surrogatepass")).digest()


def _fixed(label: str) -> Callable[[Any, Any], str]:
    return lambda _old, _new: label


def _steps_label(old: Any, new: Any) -> str:
    """Word a change of the steps: their count when it differs, else just that they changed."""
    before, after = _count(old), _count(new)
    if before == after:
        return "steps changed"
    return f"{before} step{'' if before == 1 else 's'} -> {after} step{'' if after == 1 else 's'}"


def _count(steps: Any) -> int:
    return len(steps) if isinstance(steps, list) else 0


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
Table = tuple[tuple[str, Callable[[Any, Any], str]], ...]


def _changes(old: YamlMapping, new: YamlMapping, table: Table) -> tuple[str, ...]:
    """Word what differs between two mappings.

    One label per row of `table` that differs, then "settings" when a key outside it does.
    """

    def differs(key: str) -> bool:
        normal = _NORMAL.get(key, lambda value: value)
        return _digest(normal(old.get(key))) != _digest(normal(new.get(key)))

    labels = [label(old.get(key), new.get(key)) for key, label in table if differs(key)]
    others = (old.keys() | new.keys()) - {key for key, _ in table}
    return (*labels, "settings") if any(differs(key) for key in sorted(others)) else tuple(labels)


# Job key, then the wording of its change. A new field is a new row; any other key reads "settings".
_JOB_FIELDS: Table = (
    ("name", _fixed("renamed")),
    ("needs", _fixed("needs")),
    ("if", _fixed("condition")),
    ("runs-on", _fixed("runner")),
    ("uses", _fixed("called workflow")),
    ("with", _fixed("inputs")),
    ("secrets", _fixed("secrets")),
    ("permissions", _fixed("permissions")),
    ("strategy", _fixed("matrix")),
    ("environment", _fixed("environment")),
    ("steps", _steps_label),
)
_WORKFLOW_FIELDS: Table = (
    ("permissions", _fixed("permissions")),
    ("env", _fixed("env")),
    ("concurrency", _fixed("concurrency")),
    ("defaults", _fixed("defaults")),
)


def diff_sides(base: Side, head: Side) -> list[WorkflowDiff]:
    """Return the workflows that differ between `base` and `head`, ordered by key.

    A workflow only in the head is added, one only in the base is removed, and one in both is
    listed when a job, the triggers, a workflow-level key or the file name changed. A file that
    cannot be read on either side is listed as unreadable and never compared. A file that was
    renamed with the same content is one entry, not a removal and an addition; so is a workflow
    replaced by an unreadable file of the same stem, which is listed as unreadable only.
    """
    bad = base.unreadable.keys() | head.unreadable.keys()
    old = {key: wf for key, wf in base.workflows.items() if key not in bad}
    new = {key: wf for key, wf in head.workflows.items() if key not in bad}
    renames = _renames(old, new)
    replaced = _replaced_by_unreadable(old.keys() - new.keys() - set(renames.values()), base, head)
    diffs = [_unreadable(name, base, head, replaced.get(name)) for name in sorted(bad)]
    moved = {*renames.values(), *replaced.values()}
    for key in sorted(old.keys() | new.keys()):
        if key in moved:
            continue
        was = old.get(renames[key]) if key in renames else old.get(key)
        diff = _diff_workflow(key, was, new.get(key))
        if diff is not None:
            diffs.append(diff)
    return sorted(diffs, key=lambda diff: diff.key)


def _renames(old: dict[str, Workflow], new: dict[str, Workflow]) -> dict[str, str]:
    """Pair each added workflow with a removed one: of identical content, else of the same stem.

    Pairs go in key order. The second kind is a file whose extension changed together with its
    content (`w.yml` to `w.yaml`), compared as one workflow.
    """
    gone = sorted(old.keys() - new.keys())
    by_content: dict[bytes, list[str]] = {}
    for key in gone:
        by_content.setdefault(_signature(old[key]), []).append(key)
    renames = {}
    for key in sorted(new.keys() - old.keys()):
        if candidates := by_content.get(_signature(new[key])):
            renames[key] = candidates.pop(0)
    left = {PurePosixPath(key).stem: key for key in gone if key not in renames.values()}
    for key in sorted(new.keys() - old.keys() - renames.keys()):
        if PurePosixPath(key).stem in left:
            renames[key] = left.pop(PurePosixPath(key).stem)
    return renames


def _replaced_by_unreadable(gone: set[str], base: Side, head: Side) -> dict[str, str]:
    """Pair each unreadable file that only the head has with a gone workflow of the same stem."""
    by_stem = {PurePosixPath(key).stem: key for key in sorted(gone)}
    added = head.unreadable.keys() - base.workflows.keys() - base.unreadable.keys()
    return {
        name: by_stem.pop(stem)
        for name in sorted(added)
        if (stem := PurePosixPath(name).stem) in by_stem
    }


def _signature(workflow: Workflow) -> bytes:
    return _digest([workflow.name, _events(workflow.on), workflow.jobs, workflow.settings])


def _unreadable(name: str, base: Side, head: Side, replaces: str | None) -> WorkflowDiff:
    notes = [
        f"{side}: {side_data.unreadable[name]}"
        for side, side_data in (("base", base), ("head", head))
        if name in side_data.unreadable
    ]
    source = f"{WORKFLOWS_DIR}/{name}"
    renamed_from = f"{WORKFLOWS_DIR}/{replaces}" if replaces else None
    return WorkflowDiff(
        name,
        ChangeState.UNREADABLE,
        name,
        source,
        None,
        (),
        renamed_from=renamed_from,
        note="; ".join(notes),
    )


def _diff_workflow(key: str, old: Workflow | None, new: Workflow | None) -> WorkflowDiff | None:
    shown = new if new is not None else old
    if shown is None:
        return None
    if old is None:
        return _whole(key, shown, ChangeState.ADDED, "new")
    if new is None:
        return _whole(key, shown, ChangeState.REMOVED, "removed")
    jobs = _diff_jobs(old.jobs, new.jobs)
    trigger_changed = _digest(_events(old.on)) != _digest(_events(new.on))
    settings = _changes(old.settings, new.settings, _WORKFLOW_FIELDS)
    if old.name != new.name:
        settings = ("name", *settings)
    renamed_from = old.source if old.source != new.source else None
    if not (
        trigger_changed
        or settings
        or renamed_from
        or any(job.state is not ChangeState.UNCHANGED for job in jobs)
    ):
        return None
    return WorkflowDiff(
        key,
        ChangeState.CHANGED,
        shown.name or PurePosixPath(key).stem,
        shown.source,
        shown.on,
        tuple(jobs),
        trigger_changed,
        renamed_from,
        settings,
    )


def _whole(key: str, workflow: Workflow, state: ChangeState, label: str) -> WorkflowDiff:
    jobs = tuple(JobDiff(job_id, state, (label,), job) for job_id, job in workflow.jobs.items())
    return WorkflowDiff(
        key, state, workflow.name or PurePosixPath(key).stem, workflow.source, workflow.on, jobs
    )


def _diff_jobs(old: dict[str, YamlMapping], new: dict[str, YamlMapping]) -> list[JobDiff]:
    jobs = [
        _diff_job(job_id, old[job_id], job)
        if job_id in old
        else JobDiff(job_id, ChangeState.ADDED, ("new",), job)
        for job_id, job in new.items()
    ]
    jobs += [
        JobDiff(job_id, ChangeState.REMOVED, ("removed",), job)
        for job_id, job in old.items()
        if job_id not in new
    ]
    return jobs


def _diff_job(job_id: str, old: YamlMapping, new: YamlMapping) -> JobDiff:
    labels = _changes(old, new, _JOB_FIELDS)
    state = ChangeState.CHANGED if labels else ChangeState.UNCHANGED
    changed = _digest(old.get("steps")) != _digest(new.get("steps"))
    steps = diff_steps(old.get("steps"), new.get("steps")) if changed else ()
    return JobDiff(job_id, state, labels, new, steps)


def _ref(uses: str) -> str:
    """A version for a label: a 40-character commit SHA is cut to 7, any other ref stays whole."""
    ref = uses.partition("@")[2]
    if _SHA.fullmatch(ref):
        return ref[:7]
    return ref if len(ref) <= MAX_REF_WIDTH else ref[: MAX_REF_WIDTH - 1] + "\u2026"


def _uses_label(old: Any, new: Any) -> str:
    """Word a change of `uses`: the two versions when only the version moved."""
    if (
        isinstance(old, str)
        and isinstance(new, str)
        and old.partition("@")[0] == new.partition("@")[0]
    ):
        before, after = _ref(old), _ref(new)
        return f"version {before} -> {after}" if before != after else "version"
    return "action"


# Step key, then the wording of its change; any other key reads "settings".
_STEP_FIELDS: Table = (
    ("name", _fixed("name")),
    ("uses", _uses_label),
    ("with", _fixed("inputs")),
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


# After the identical steps are paired, steps are paired by these keys in turn.
_STEP_MATCHERS: tuple[Callable[[YamlMapping], Any], ...] = (
    _scalar_key("id"),
    _scalar_key("name"),
    _action_key,
)


def _pair_identical(old: list[YamlMapping], new: list[YamlMapping]) -> dict[int, int]:
    """Pair steps with the same content, keeping their order.

    The common start and end first, then the longest common run of what is between them (greedy,
    in order, past `MAX_LCS_CELLS`).
    """
    a, b = [_digest(step) for step in old], [_digest(step) for step in new]
    start = 0
    while start < min(len(a), len(b)) and a[start] == b[start]:
        start += 1
    end = 0
    while end < min(len(a), len(b)) - start and a[-1 - end] == b[-1 - end]:
        end += 1
    pairs = {i: i for i in range(start)}
    pairs |= {len(b) - 1 - k: len(a) - 1 - k for k in range(end)}
    middle_a, middle_b = range(start, len(a) - end), range(start, len(b) - end)
    pairs |= _common_run(a, b, middle_a, middle_b)
    return pairs


def _common_run(a: list[bytes], b: list[bytes], rows: range, columns: range) -> dict[int, int]:
    if not rows or not columns:
        return {}
    if len(rows) * len(columns) > MAX_LCS_CELLS:
        free: dict[bytes, deque[int]] = defaultdict(deque)
        for i in rows:
            free[a[i]].append(i)
        return {j: free[b[j]].popleft() for j in columns if free[b[j]]}
    size = [[0] * (len(columns) + 1) for _ in range(len(rows) + 1)]
    for r in range(len(rows) - 1, -1, -1):
        for c in range(len(columns) - 1, -1, -1):
            same = a[rows[r]] == b[columns[c]]
            size[r][c] = size[r + 1][c + 1] + 1 if same else max(size[r + 1][c], size[r][c + 1])
    pairs, r, c = {}, 0, 0
    while r < len(rows) and c < len(columns):
        if a[rows[r]] == b[columns[c]]:
            pairs[columns[c]] = rows[r]
            r, c = r + 1, c + 1
        elif size[r + 1][c] >= size[r][c + 1]:
            r += 1
        else:
            c += 1
    return pairs


def match_steps(old: list[YamlMapping], new: list[YamlMapping]) -> dict[int, int]:
    """Pair each step of `new` with a step of `old`; returns new index -> old index.

    Identical steps pair first, in order. Then, in turn: same `id`, same `name`, same action
    without its version, and last by position among what is left (only between steps of the same
    kind).
    """
    pairs = _pair_identical(old, new)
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
    labels = _changes(old, new, _STEP_FIELDS)
    return (*labels, "moved") if moved else labels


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
