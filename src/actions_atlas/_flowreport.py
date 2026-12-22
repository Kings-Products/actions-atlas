"""Assembles the Markdown of a pull request comment from the workflow diffs.

Names and files come from the pull request, so they only appear in code spans, which GitHub never
turns into links, mentions, issue references or HTML.
"""

import re

from ._flowdiff import ChangeState, WorkflowDiff
from ._flowdraw import LEGEND, job_title, render_diagram, shorten
from ._flowfiles import clean_name

MAX_COMMENT_CHARS = 65_536
"""GitHub's limit for the body of a comment."""
MAX_DRAWN_WORKFLOWS = 5
_RESERVED_CHARS = 1_000
"""Room kept for the list of workflows that are not drawn."""
_MAX_LIST_ITEMS = 100
_TEXT_WIDTH = 80


def code_span(text: str) -> str:
    """Return `text` as one Markdown code span, whatever backticks or line breaks it holds.

    Unprintable characters become spaces: a direction override would show another name.
    """
    printable = "".join(c if c.isprintable() else " " for c in clean_name(text))
    flat = shorten(printable, _TEXT_WIDTH) or "-"
    longest = max((len(run) for run in re.findall(r"`+", flat)), default=0)
    fence = "`" * (longest + 1)
    pad = " " if flat.startswith("`") or flat.endswith("`") else ""
    return f"{fence}{pad}{flat}{pad}{fence}"


def render_comment(diffs: list[WorkflowDiff]) -> str:
    """Return the Markdown for `diffs`, or an empty string when nothing changed."""
    sections: list[str] = []
    used = 0
    skipped: list[WorkflowDiff] = []
    for position, diff in enumerate(diffs):
        section = _section(diff) if position < MAX_DRAWN_WORKFLOWS else None
        room = MAX_COMMENT_CHARS - _RESERVED_CHARS - used
        if section is not None and len(section) > room:
            section = _list_section(diff)
        if section is None or len(section) > room:
            skipped.append(diff)
            continue
        sections.append(section)
        used += len(section) + 1
    if skipped:
        sections.append(_skipped_list(skipped, MAX_COMMENT_CHARS - used))
    return "\n".join(sections)


_STATE_WORDS = {
    ChangeState.ADDED: "new workflow",
    ChangeState.CHANGED: "changed",
    ChangeState.REMOVED: "removed",
    ChangeState.UNREADABLE: "could not be read",
}


def _state_word(diff: WorkflowDiff) -> str:
    if diff.renamed_from and diff.state is not ChangeState.UNREADABLE:
        return "renamed"
    return _STATE_WORDS[diff.state]


def _heading(diff: WorkflowDiff) -> str:
    file = code_span(diff.source)
    if diff.renamed_from:
        file += f", renamed from {code_span(diff.renamed_from)}"
    text = f"### {code_span(diff.name)}, {_state_word(diff)}\n<sub>{file}</sub>\n"
    changes = [*(["trigger"] if diff.trigger_changed else []), *diff.settings_changed]
    return text + (f"\nWorkflow-level changes: {', '.join(changes)}.\n" if changes else "")


def _section(diff: WorkflowDiff) -> str:
    if diff.state is ChangeState.UNREADABLE:
        return f"{_heading(diff)}\nNot compared, it could not be read: {code_span(diff.note)}\n"
    diagram = render_diagram(diff)
    if diagram is None:
        return _list_section(diff)
    states = {job.state for job in diff.jobs} | {s.state for job in diff.jobs for s in job.steps}
    if diff.trigger_changed:
        states.add(ChangeState.CHANGED)
    legend = ", ".join(text for state, text in LEGEND.items() if state in states)
    legend_line = f"Legend: {legend}.\n" if legend else ""
    return f"{_heading(diff)}\n```mermaid\n{diagram}\n```\n\n{legend_line}"


def _list_section(diff: WorkflowDiff) -> str:
    """The fallback for a workflow too large to draw: its changed jobs as a list."""
    if diff.state is ChangeState.UNREADABLE:
        return _section(diff)
    items = [
        f"- {code_span(job_title(job))} ({code_span(job.job_id)}): "
        f"{', '.join(job.labels) or job.state}"
        for job in diff.jobs
        if job.state is not ChangeState.UNCHANGED
    ]
    more = len(items) - _MAX_LIST_ITEMS
    items = items[:_MAX_LIST_ITEMS] + ([f"- ... and {more} more"] if more > 0 else [])
    return (
        f"{_heading(diff)}\nThe diagram is too large to render. Changed jobs:\n\n"
        + "\n".join(items)
        + "\n"
    )


def _skipped_list(diffs: list[WorkflowDiff], room: int) -> str:
    head = f"<details>\n<summary>{len(diffs)} more changed workflows, not drawn</summary>\n\n"
    tail = "\n</details>\n"
    lines: list[str] = []
    used = len(head) + len(tail) + 40
    for number, diff in enumerate(diffs):
        line = f"- {code_span(diff.name)} ({code_span(diff.source)}), {_state_word(diff)}"
        if used + len(line) + 1 > room:
            lines.append(f"- ... and {len(diffs) - number} more")
            break
        lines.append(line)
        used += len(line) + 1
    return head + "\n".join(lines) + "\n" + tail
