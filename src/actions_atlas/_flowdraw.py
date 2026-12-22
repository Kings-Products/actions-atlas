"""Draws the jobs of one workflow diff as a vertical Mermaid flowchart.

Everything that comes from the repository is hostile text. It only ever reaches the diagram inside
a quoted node or edge label, after `escape` has turned every character that is not a plain word,
space or a few harmless marks into a numeric entity (`#62;`). Node ids are generated.
"""

import re
from collections import deque
from typing import Any

from ._flowdiff import ChangeState, JobDiff, StepDiff, WorkflowDiff

MAX_DIAGRAM_CHARS = 50_000
"""Mermaid's default `maxTextSize`: a larger diagram is not rendered."""
MAX_EDGES = 500
"""Mermaid's default `maxEdges`."""

_UNSAFE = re.compile(r"[^\w .,/+=:'-]|:(?=//)")
_OUTPUT_PREFIX = re.compile(r"needs\.[\w-]+\.outputs\.")
MAX_REDUCED_JOBS = 300
"""Above this many jobs every `needs` edge is drawn: the diagram is too big to read anyway."""
_NAME_WIDTH = 40
_CONDITION_WIDTH = 60
_TRIGGER_LINES = 4
_TRIGGER_VALUES = 3
MAX_STEP_NODES = 12
"""Most step nodes drawn inside one job; the rest is summed in a "+N more" node."""

_CLASSES = {
    ChangeState.ADDED: ("added", "stroke:#2da44e,stroke-width:3px"),
    ChangeState.CHANGED: ("changed", "stroke:#bf8700,stroke-width:3px"),
    ChangeState.REMOVED: ("removed", "stroke:#cf222e,stroke-width:3px,stroke-dasharray:6 4"),
}
LEGEND = {
    ChangeState.ADDED: "green = new",
    ChangeState.CHANGED: "amber = changed",
    ChangeState.REMOVED: "red dashed = removed",
}


def escape(text: str) -> str:
    """Make `text` safe inside a quoted Mermaid label.

    Whitespace collapses to single spaces and unprintable characters become spaces; everything
    except word characters, space and `.,/+=:'-` (and a colon followed by `//`) is written as a
    numeric entity, so the text can open no bracket, quote, tag, directive or link.
    """
    clean = " ".join("".join(c if c.isprintable() else " " for c in text).split())
    return _UNSAFE.sub(lambda found: f"#{ord(found.group())};", clean)


def shorten(text: str, width: int) -> str:
    """Collapse whitespace and cut `text` to `width` characters, ending in an ellipsis."""
    text = " ".join(text.split())
    return text if len(text) <= width else text[: width - 1].rstrip() + "…"


def job_title(job: JobDiff) -> str:
    """Return the display name of a job: its `name` when it has a plain one, else its id."""
    name = _scalar(job.job.get("name"))
    return name if name else job.job_id


def render_diagram(diff: WorkflowDiff) -> str | None:
    """Return the Mermaid source of a workflow diff, or None when Mermaid would refuse it."""
    if len(diff.jobs) > MAX_EDGES:
        return None
    order = _ordered(diff.jobs)
    ids = {job.job_id: f"j{number}" for number, job in enumerate(order, start=1)}
    trigger = _trigger_text(diff.on) + ("<br/>trigger changed" if diff.trigger_changed else "")
    lines = ["flowchart TD", f'    t0(["{trigger}"])']
    classes: dict[ChangeState, list[str]] = {state: [] for state in _CLASSES}
    if diff.trigger_changed:
        classes[ChangeState.CHANGED].append("t0")
    heads = {job.job_id for job in order if job.state is not ChangeState.REMOVED}
    needs = _drawn_needs(order, ids, heads)
    for job in order:
        node = ids[job.job_id]
        unknown = any(need not in _known(job, ids, heads) for need in _needs(job.job))
        if job.steps:
            lines += _subgraph(job, node, classes, unknown)
        else:
            lines.append(f'    {node}["{_node_text(job, unknown)}"]')
        if job.state in classes:
            classes[job.state].append(node)
    for job in order:
        for source, label in _incoming(job, ids, needs):
            lines.append(_edge(source, ids[job.job_id], label, job.state))
    for state, (name, style) in _CLASSES.items():
        if classes[state]:
            lines.insert(1, f"    classDef {name} {style};")
            lines.append(f"    class {','.join(classes[state])} {name};")
    text = "\n".join(lines)
    return text if len(text) <= MAX_DIAGRAM_CHARS and text.count("->") <= MAX_EDGES else None


def _subgraph(
    job: JobDiff, node: str, classes: dict[ChangeState, list[str]], unknown: bool
) -> list[str]:
    """Draw a job whose steps changed as a box holding its steps, top to bottom."""
    shown, hidden = _step_nodes(job.steps)
    title = "<br/>".join(
        [f"<b>{escape(shorten(job_title(job), _NAME_WIDTH))}</b>"]
        + ([escape(", ".join(_labels(job, unknown)))] if job.labels or unknown else [])
    )
    lines = [f'    subgraph {node}["{title}"]', "        direction TB"]
    previous = None
    for number, (state, text) in enumerate(shown, start=1):
        step_id = f"{node}s{number}"
        lines.append(f'        {step_id}["{text}"]')
        if previous:
            arrow = "-.->" if state is ChangeState.REMOVED else "-->"
            lines.append(f"        {previous} {arrow} {step_id}")
        previous = step_id
        if state in classes:
            classes[state].append(step_id)
    if hidden:
        lines.append(f'        {node}s{len(shown) + 1}["+{hidden} more"]')
        lines.append(f"        {previous} --> {node}s{len(shown) + 1}")
    lines.append("    end")
    return lines


def _step_nodes(steps: tuple[StepDiff, ...]) -> tuple[list[tuple[ChangeState, str]], int]:
    """Return the first nodes of a job's steps (state, label HTML) and how many steps are left."""
    nodes: list[tuple[ChangeState, str]] = []
    for position, step in enumerate(steps):
        if len(nodes) == MAX_STEP_NODES:
            return nodes, sum(max(rest.unchanged, 1) for rest in steps[position:])
        nodes.append((step.state, _step_text(step)))
    return nodes, 0


def _step_text(step: StepDiff) -> str:
    if step.state is ChangeState.UNCHANGED:
        return f"{step.unchanged} step{'' if step.unchanged == 1 else 's'} unchanged"
    parts = [f"<b>{escape(shorten(step_title(step.step), _NAME_WIDTH))}</b>"]
    return "<br/>".join([*parts, escape(", ".join(step.labels))])


def step_title(step: dict[str, Any]) -> str:
    """Name a step: its `name`, else the action it uses, else the first line of its script."""
    name = _scalar(step.get("name"))
    if name:
        return name
    uses = _scalar(step.get("uses"))
    if uses:
        return _action_name(uses)
    script = _scalar(step.get("run"))
    first = next((line for line in (script or "").splitlines() if line.strip()), "")
    return first.strip() or "step"


def _known(job: JobDiff, ids: dict[str, str], heads: set[str]) -> dict[str, str] | set[str]:
    """The jobs a `needs` may name: those of the file the job is written in.

    A removed job is written in the base, where every drawn job but the new ones existed; any other
    job is written in the head, so a job removed since is not there to be needed.
    """
    return ids if job.state is ChangeState.REMOVED else heads


def _drawn_needs(
    order: list[JobDiff], ids: dict[str, str], heads: set[str]
) -> dict[str, list[str]]:
    """Return the `needs` of each job without those another need already implies (A, B, B -> A)."""
    direct = {
        job.job_id: [
            n
            for n in dict.fromkeys(_needs(job.job))
            if n in _known(job, ids, heads) and n != job.job_id
        ]
        for job in order
    }
    if len(order) > MAX_REDUCED_JOBS:
        return direct
    ancestors: dict[str, set[str]] = {}

    def reach(start: str) -> set[str]:
        if start not in ancestors:
            seen: set[str] = set()
            todo = list(direct[start])
            while todo:
                found = todo.pop()
                if found not in seen:
                    seen.add(found)
                    todo += direct[found]
            ancestors[start] = seen
        return ancestors[start]

    return {
        job_id: [
            a
            for a in needs
            if not any(b != a and a in reach(b) and b not in reach(a) for b in needs)
        ]
        for job_id, needs in direct.items()
    }


def _incoming(
    job: JobDiff, ids: dict[str, str], needs: dict[str, list[str]]
) -> list[tuple[str, str]]:
    """Return (source node, edge label) for each edge into `job`; the trigger when it needs none.

    Only the first edge carries the job's condition.
    """
    sources = [ids[need] for need in needs[job.job_id]] or ["t0"]
    label = _condition_label(job.job.get("if"))
    return [(source, label if number == 0 else "") for number, source in enumerate(sources)]


def _edge(source: str, target: str, label: str, state: ChangeState) -> str:
    arrow = "-.->" if state is ChangeState.REMOVED else "-->"
    return (
        f'    {source} {arrow}|"{label}"| {target}' if label else f"    {source} {arrow} {target}"
    )


def _condition_label(condition: Any) -> str:
    text = _scalar(condition)
    if text is None:
        return ""
    text = text.strip()
    if text.startswith("${{") and text.endswith("}}") and len(text) >= 5:
        inner = text[3:-2]
        if "${{" not in inner and "}}" not in inner:
            text = inner.strip()
    text = _OUTPUT_PREFIX.sub("", text).removeprefix("github.event.")
    return escape(shorten(f"if {text}", _CONDITION_WIDTH))


def _labels(job: JobDiff, unknown: bool) -> tuple[str, ...]:
    """The words under a job's name: what changed, and a `needs` that names no job."""
    return (*job.labels, "needs unknown job") if unknown else job.labels


def _node_text(job: JobDiff, unknown: bool) -> str:
    parts = [
        f"<b>{escape(shorten(job_title(job), _NAME_WIDTH))}</b>",
        escape(_what_it_does(job.job)),
    ]
    if labels := _labels(job, unknown):
        parts.append(escape(", ".join(labels)))
    return "<br/>".join(parts)


def _what_it_does(job: dict[str, Any]) -> str:
    """Say what a job does in the fewest words the code gives."""
    called = _scalar(job.get("uses"))
    if called:
        return shorten(called.split("@")[0].rsplit("/", 1)[-1], _NAME_WIDTH)
    steps = job.get("steps")
    steps = steps if isinstance(steps, list) else []
    if len(steps) == 1 and isinstance(steps[0], dict) and _scalar(steps[0].get("uses")):
        return shorten(_action_name(_scalar(steps[0].get("uses")) or ""), _NAME_WIDTH)
    return f"{len(steps)} step" + ("" if len(steps) == 1 else "s")


def _action_name(uses: str) -> str:
    if uses.startswith("./"):
        return uses.rstrip("/").rsplit("/", 1)[-1]
    path = uses.split("@")[0].split("/")
    return "/".join(path) if len(path) <= 2 else path[-1]


def _trigger_text(on: Any) -> str:
    lines = [shorten(line, _NAME_WIDTH) for line in _trigger_lines(on)] or ["no trigger"]
    if len(lines) > _TRIGGER_LINES:
        lines = [*lines[:_TRIGGER_LINES], f"+{len(lines) - _TRIGGER_LINES} more"]
    return "<br/>".join(escape(line) for line in lines)


def _trigger_lines(on: Any) -> list[str]:
    if isinstance(on, str):
        return [on]
    if isinstance(on, list):
        return [str(event) for event in on if _scalar(event)]
    if isinstance(on, dict):
        return [_trigger_line(str(event), config) for event, config in on.items()]
    return []


def _trigger_line(event: str, config: Any) -> str:
    """Return `push: main`, `push: tags v*` or `schedule: <cron>`; the bare event otherwise."""
    if event == "schedule" and isinstance(config, list):
        crons = [_scalar(item.get("cron")) for item in config if isinstance(item, dict)]
        return _with_values(event, "", [cron for cron in crons if cron])
    if isinstance(config, dict):
        for key, prefix in (("branches", ""), ("tags", "tags ")):
            values = config.get(key)
            values = [values] if isinstance(values, str) else values
            if isinstance(values, list) and values:
                return _with_values(event, prefix, [text for v in values if (text := _scalar(v))])
    return event


def _with_values(event: str, prefix: str, values: list[str]) -> str:
    shown = ", ".join(values[:_TRIGGER_VALUES]) + (", ..." if len(values) > _TRIGGER_VALUES else "")
    return f"{event}: {prefix}{shown}" if values else event


def _ordered(jobs: tuple[JobDiff, ...]) -> list[JobDiff]:
    """Order jobs so a job follows the jobs it needs, in one pass.

    Jobs that need nothing come first, in file order, then each job as soon as its needs are all
    placed. When only a cycle is left, the first job of the file order that is still unplaced starts
    it.
    """
    by_id = {job.job_id: job for job in jobs}
    waiting = {
        job.job_id: {need for need in _needs(job.job) if need in by_id and need != job.job_id}
        for job in jobs
    }
    dependents: dict[str, list[str]] = {}
    for job_id, needs in waiting.items():
        for need in needs:
            dependents.setdefault(need, []).append(job_id)
    queue = deque(job_id for job_id, needs in waiting.items() if not needs)
    ordered: list[JobDiff] = []
    placed: set[str] = set()
    unplaced = iter(by_id)
    while len(ordered) < len(by_id):
        if not queue:
            queue.append(next(job_id for job_id in unplaced if job_id not in placed))
        job_id = queue.popleft()
        if job_id in placed:
            continue
        placed.add(job_id)
        ordered.append(by_id[job_id])
        for dependent in dependents.get(job_id, ()):
            waiting[dependent].discard(job_id)
            if not waiting[dependent]:
                queue.append(dependent)
    return ordered


def _needs(job: dict[str, Any]) -> list[str]:
    needs = job.get("needs")
    values = needs if isinstance(needs, list) else [needs]
    return [text for value in values if (text := _scalar(value))]


def _scalar(value: Any) -> str | None:
    """Return a string, number or boolean as text; None for anything else (including empty)."""
    if isinstance(value, bool):
        return str(value).lower()
    if isinstance(value, str | int | float):
        return str(value) or None
    return None
