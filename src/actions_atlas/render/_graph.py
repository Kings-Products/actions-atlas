"""The job graph of a workflow: columns by `needs` depth, cards, terminals and the legend."""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from markupsafe import Markup, escape

from ..model import Handoff, HandoffKind, Handoffs, RunnerOs
from ._context import SiteContext, UsesKind
from ._links import PageLinks
from ._names import dom_id
from ._runners import job_runner, os_class
from ._steps import first_line
from ._text import as_list, condition_of, mapping, plural, text_of
from ._views import (
    FlowItem,
    FlowLists,
    FlowPart,
    GraphBody,
    GraphColumn,
    JobCard,
    JobMark,
    JobStep,
    LegendItem,
    LegendKind,
    LineStyle,
    Link,
    Terminal,
    TerminalSide,
)

MIN_JOB_WIDTH = 200
MAX_JOB_WIDTH = 320
SINGLE_JOB_WIDTH = 420
CHAR_WIDTH = 8.6
CARD_PADDING = 32
MARKER_SIZE = 24
VALUE_MARKER_SIZE = 18
LANE_HEIGHT = MARKER_SIZE + 4
LANE_FIRST = MARKER_SIZE // 2 + 2
TERMINAL_LANE_HEIGHT = 14
BASE_PADDING = 12
POSSIBLE_MARK = "possible"
_KIND_ICON = {
    HandoffKind.RUN_ARTIFACT: "box",
    HandoffKind.RELEASE_ASSET: "tag",
    HandoffKind.PAGES: "globe",
}
_KIND_LABEL = {
    HandoffKind.RUN_ARTIFACT: "Run artifact",
    HandoffKind.RELEASE_ASSET: "Release asset",
    HandoffKind.PAGES: "GitHub Pages",
}
_KIND_DESTINATION = {
    HandoffKind.RUN_ARTIFACT: "kept in the run",
    HandoffKind.RELEASE_ASSET: "attached to a release",
    HandoffKind.PAGES: "GitHub Pages",
}
_MAY_LEAVE = {
    HandoffKind.RUN_ARTIFACT: "may be kept in the run",
    HandoffKind.RELEASE_ASSET: "may be attached to a release",
    HandoffKind.PAGES: "may be published to GitHub Pages",
}
_MAY_ENTER = "may come from outside the run"
_OS_LEGEND = (
    ("linux", "Linux", "linux"),
    ("windows", "Windows", "windows"),
    ("macos", "macOS", "macos"),
    ("expr", "Expression", "variable"),
    ("call", "Calls a workflow", "workflow"),
)


def shown_handoffs(handoffs: Handoffs) -> Handoffs:
    """The handoffs to draw: an uncertain exit whose artifact an edge already carries is dropped.

    The edge says where the file goes; the exit only repeated that it might not be taken.
    """
    carried = {(edge.producer, name) for edge in handoffs.edges for name in edge.files}
    exits = [
        row
        for row in handoffs.exits
        if not (
            row.uncertain
            and row.kind == HandoffKind.RUN_ARTIFACT
            and (row.job, row.name) in carried
        )
    ]
    return Handoffs(handoffs.edges, exits, handoffs.entries)


def may_leave(kind: str) -> str:
    """What a file that only may leave the run does, spelt out."""
    return _MAY_LEAVE.get(kind, f"may leave as {kind}")


def kind_icon(kind: str) -> str:
    """Icon of a handoff kind; unknown kinds use the box."""
    return _KIND_ICON.get(kind, "box")


def kind_label(kind: str) -> str:
    """Label of a handoff kind; unknown kinds show as written."""
    return _KIND_LABEL.get(kind, kind)


def existing_needs(jobs: dict[str, Any], job_id: str) -> list[str]:
    """The `needs` of a job that name a job of the workflow."""
    return [str(n) for n in as_list(mapping(jobs[job_id]).get("needs")) if str(n) in jobs]


def column_depths(jobs: dict[str, Any]) -> dict[str, int]:
    """Column of each job: one after its deepest dependency.

    A dependency that closes a cycle is ignored, so cyclic workflows still get a layout.
    """
    depth: dict[str, int] = {}
    started: set[str] = set()
    for root in jobs:
        if root in started:
            continue
        started.add(root)
        stack = [(root, iter(existing_needs(jobs, root)))]
        while stack:
            job, pending = stack[-1]
            for dependency in pending:
                if dependency not in started:
                    started.add(dependency)
                    stack.append((dependency, iter(existing_needs(jobs, dependency))))
                    break
            else:
                done = [depth[d] for d in existing_needs(jobs, job) if d in depth]
                depth[job] = 1 + max(done) if done else 0
                stack.pop()
    return depth


def job_width(jobs: dict[str, Any]) -> int:
    """Card width: wide enough for the longest job id on one line."""
    if len(jobs) == 1:
        return SINGLE_JOB_WIDTH
    longest = max(len(job_id) for job_id in jobs)
    return max(MIN_JOB_WIDTH, min(MAX_JOB_WIDTH, int(longest * CHAR_WIDTH + CARD_PADDING)))


def via_html(ctx: SiteContext, links: PageLinks, via: str) -> Markup:
    """Where a handoff happens: this job, a local action or a called workflow."""
    if via == "step":
        return Markup("a step of this job")
    if via.startswith("workflow "):
        name = via.split(" ", 1)[1]
        if ctx.pages.has_workflow(name):
            return Markup('workflow <a class="id" href="{}">{}</a>').format(
                links.workflow(name), name
            )
    elif ctx.pages.has_action(via):
        return Markup('action <a class="id" href="{}">{}</a>').format(links.action(via), via)
    return escape(via)


def _marks(ctx: SiteContext, job: dict[str, Any]) -> tuple[JobMark, ...]:
    marks = []
    condition = condition_of(job)
    if condition:
        marks.append(JobMark("if", f"if: {condition}"))
    matrix = mapping(job.get("strategy")).get("matrix")
    if matrix:
        axes = " \u00d7 ".join(k for k in mapping(matrix) if k not in ("include", "exclude"))
        marks.append(JobMark(f"matrix: {axes}" if axes else "matrix", f"matrix: {axes}", axes=True))
    if "uses" in job:
        kind = ctx.resolve_uses(job["uses"]).kind
        marks.append(JobMark("calls action" if kind is UsesKind.ACTION else "calls workflow"))
    return tuple(marks)


def _job_step(links: PageLinks, ctx: SiteContext, card_id: str, index: int, raw: Any) -> JobStep:
    step = mapping(raw)
    name = text_of(step.get("name"))
    condition = condition_of(step)
    href = sub = kind = None
    if "uses" in step:
        uses = str(step["uses"])
        target = ctx.resolve_uses(uses)
        if target.kind == "action":
            href = links.action(target.target)
            label = name or target.target
            sub = target.target if name and name != target.target else None
        else:
            label = name or uses
            sub = uses if name else None
    else:
        label = name or first_line(step.get("run"))
        kind = "run"
    return JobStep(
        index=index,
        label=label,
        href=href,
        sub=sub,
        kind=kind,
        condition=condition,
        condition_id=dom_id(card_id, "if", str(index)) if condition else None,
    )


def _flow_lists(
    ctx: SiteContext, links: PageLinks, job_id: str, handoffs: Handoffs
) -> FlowLists | None:
    receives, passes_on = [], []
    for edge in handoffs.edges:
        parts = tuple(
            [FlowPart("file", f) for f in edge.files] + [FlowPart("value", v) for v in edge.values]
        )
        if edge.consumer == job_id and parts:
            receives.append(FlowItem(f"from {edge.producer}", parts, possible=edge.uncertain))
        if edge.producer == job_id and parts:
            passes_on.append(FlowItem(f"to {edge.consumer}", parts, possible=edge.uncertain))
    for entry in (e for e in handoffs.entries if e.job == job_id):
        receives.append(
            FlowItem(
                f"{'may come from outside' if entry.uncertain else 'from outside'}"
                f" · {kind_label(entry.kind)}",
                (FlowPart(kind_icon(entry.kind), entry.name, mono=False),),
                via=via_html(ctx, links, entry.via),
                possible=entry.uncertain,
            )
        )
    for leaving in (e for e in handoffs.exits if e.job == job_id):
        where = (
            may_leave(leaving.kind)
            if leaving.uncertain
            else _KIND_DESTINATION.get(leaving.kind, leaving.kind)
        )
        passes_on.append(
            FlowItem(
                f"out · {where}",
                (FlowPart(kind_icon(leaving.kind), leaving.name),),
                via=via_html(ctx, links, leaving.via),
                condition=leaving.condition,
                possible=leaving.uncertain,
            )
        )
    return FlowLists(tuple(receives), tuple(passes_on)) if receives or passes_on else None


def indirect_producers(handoffs: Handoffs, job_id: str, needs: list[str]) -> list[str]:
    """Jobs that hand something to `job_id` without being among its own `needs`."""
    return list(
        dict.fromkeys(
            edge.producer
            for edge in handoffs.edges
            if edge.consumer == job_id
            and edge.producer not in needs
            and (edge.files or edge.values)
        )
    )


@dataclass(frozen=True)
class _Layout:
    """What every card of one graph needs to know about the whole graph."""

    page_id: str
    jobs: dict[str, Any]
    job_os: Mapping[str, RunnerOs]
    depth: dict[str, int]
    handoffs: Handoffs
    open_cards: bool


def _job_card(ctx: SiteContext, links: PageLinks, layout: _Layout, job_id: str) -> JobCard:
    job = mapping(layout.jobs[job_id])
    depth, system = layout.depth, layout.job_os[job_id]
    needs = existing_needs(layout.jobs, job_id)
    card_id = dom_id(layout.page_id, "steps", job_id)
    runner = job_runner(ctx, links, job, system)
    calls = None
    steps: tuple[JobStep, ...] = ()
    if "uses" in job:
        calls = Link(runner.label, runner.href or "") if runner and runner.href else None
    else:
        steps = tuple(
            _job_step(links, ctx, card_id, i, s) for i, s in enumerate(as_list(job.get("steps")), 1)
        )
    return JobCard(
        id=job_id,
        column=depth[job_id],
        needs=tuple(needs),
        drawn_needs=tuple(n for n in needs if depth[n] < depth[job_id]),
        indirect_needs=tuple(
            n
            for n in indirect_producers(layout.handoffs, job_id, needs)
            if n in depth and depth[n] < depth[job_id]
        ),
        os_class=os_class(job, system),
        runner=runner,
        marks=_marks(ctx, job),
        steps=steps,
        calls=calls,
        open=layout.open_cards,
        steps_id=card_id,
        step_count=f"{len(steps)} step{'s' if len(steps) != 1 else ''}",
        flow=_flow_lists(ctx, links, job_id, layout.handoffs),
    )


def _terminals(side: TerminalSide, items: list[Handoff]) -> tuple[Terminal, ...]:
    def possible(item: Handoff) -> str:
        if not item.uncertain:
            return ""
        return _MAY_ENTER if side is TerminalSide.IN else may_leave(item.kind)

    return tuple(
        Terminal(side, i, t.job, kind_label(t.kind), kind_icon(t.kind), t.name, possible(t))
        for i, t in enumerate(items)
    )


def _legend(
    jobs: dict[str, Any],
    job_os: Mapping[str, RunnerOs],
    handoffs: Handoffs,
    needs_drawn: bool,
    indirect_drawn: bool,
) -> tuple[LegendItem, ...]:
    items = []
    classes = {os_class(mapping(j), job_os[job_id]) for job_id, j in jobs.items()}
    for css, label, icon in _OS_LEGEND:
        if css in classes:
            items.append(LegendItem(LegendKind.SWATCH, label, icon=icon, os_class=css))
    if any(condition_of(mapping(j)) for j in jobs.values()):
        items.append(LegendItem(LegendKind.MARK, "conditional", mark="if"))
    if any(mapping(mapping(j).get("strategy")).get("matrix") for j in jobs.values()):
        items.append(LegendItem(LegendKind.MARK, "matrix axes", mark="matrix"))
    if needs_drawn:
        items.append(LegendItem(LegendKind.LINE, "needs"))
    if indirect_drawn:
        items.append(
            LegendItem(LegendKind.LINE, "passed on past a job in between", line=LineStyle.DOTTED)
        )
    if any(e.files for e in handoffs.edges):
        items.append(LegendItem(LegendKind.HANDOFF, "file passed on", icon="file"))
    if any(e.values and not e.files for e in handoffs.edges):
        items.append(LegendItem(LegendKind.HANDOFF, "value passed on", icon="value"))
    if handoffs.entries:
        items.append(
            LegendItem(LegendKind.LINE, "comes from outside the run", line=LineStyle.DASHED)
        )
    if handoffs.exits:
        items.append(LegendItem(LegendKind.LINE, "leaves the workflow", line=LineStyle.DASHED))
    kinds = list(dict.fromkeys(t.kind for t in [*handoffs.entries, *handoffs.exits]))
    items += [LegendItem(LegendKind.SWATCH, kind_label(k), icon=kind_icon(k)) for k in kinds]
    if _possible_count(handoffs):
        items.append(
            LegendItem(
                LegendKind.MARK,
                "only a possibility: it depends on a value known when the workflow runs",
                mark=POSSIBLE_MARK,
            )
        )
    return tuple(items)


def _possible_edges(handoffs: Handoffs) -> int:
    """How many edges that carry a file or a value rest on a guess."""
    return sum(1 for edge in handoffs.edges if edge.uncertain and (edge.files or edge.values))


def _possible_count(handoffs: Handoffs) -> int:
    """How many edges, entries and exits to draw rest on a guess."""
    return _possible_edges(handoffs) + sum(
        1 for row in [*handoffs.entries, *handoffs.exits] if row.uncertain
    )


@dataclass(frozen=True)
class _Counts:
    """The numbers the caption of a graph reports."""

    jobs: int
    columns: int
    edges: int
    indirect: int
    skipped: int
    entries: int
    exits: int
    possible_entries: int
    possible_exits: int
    possible_edges: int


def _caption(single: bool, counts: _Counts) -> Markup:
    if single:
        text = Markup("One job; its steps open in the card.")
    else:
        text = Markup('{} in {} by <span class="id">needs</span> depth · {}').format(
            plural(counts.jobs, "job"),
            plural(counts.columns, "column"),
            plural(counts.edges, "dependency", "dependencies"),
        )
        if counts.indirect:
            text += Markup(", {} past a job in between").format(
                plural(counts.indirect, "hand-over")
            )
        if counts.skipped:
            text += Markup(", {} routed above the cards, each in its own lane").format(
                counts.skipped
            )
        text += "."
    parts = []
    sure_entries = counts.entries - counts.possible_entries
    sure_exits = counts.exits - counts.possible_exits
    if sure_entries:
        parts.append(f"{plural(sure_entries, 'file')} from outside the run")
    if counts.possible_entries:
        parts.append(
            f"{plural(counts.possible_entries, 'file')} that may come from outside the run"
        )
    if sure_exits:
        parts.append(f"{plural(sure_exits, 'output')} leaving the workflow")
    if counts.possible_exits:
        parts.append(f"{plural(counts.possible_exits, 'output')} that may be kept in the run")
    if counts.possible_edges:
        parts.append(f"{plural(counts.possible_edges, 'hand-over')} that may not happen")
    if parts:
        summary = ", ".join(parts)
        text += Markup(" {}.").format(summary[0].upper() + summary[1:])
    return text


def _data_json(ctx: SiteContext, links: PageLinks, handoffs: Handoffs) -> Markup:
    """The handoffs as JSON for the popovers, safe inside a `<script>` element."""
    data = handoffs.to_dict()
    for side in ("entries", "exits"):
        for row in data[side]:
            row["label"] = kind_label(row["kind"])
            row["viaHtml"] = str(via_html(ctx, links, row["via"]))
    text = json.dumps(data, ensure_ascii=False)
    return Markup(text.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026"))


def _order_entry(job_id: str, job: Any) -> str:
    needs = ", ".join(map(str, as_list(mapping(job).get("needs"))))
    return f"{job_id} (needs {needs or 'nothing'})"


def geometry_css() -> str:
    """The sizes the script and the style sheet share, as custom properties.

    Lanes, marker sizes and the room above the cards are decided here only: the padding of the
    graph is computed from them, and the script reads them back to route the edges.
    """
    sizes = {
        "--lane-h": LANE_HEIGHT,
        "--lane-first": LANE_FIRST,
        "--term-lane-h": TERMINAL_LANE_HEIGHT,
        "--marker": MARKER_SIZE,
        "--marker-value": VALUE_MARKER_SIZE,
    }
    return "; ".join(f"{name}: {size}px" for name, size in sizes.items())


def graph_body(ctx: SiteContext, links: PageLinks, page_id: str, workflow_key: str) -> GraphBody:
    """The graph of a workflow that has at least one job."""
    workflow = ctx.model.workflows[workflow_key]
    jobs, handoffs = workflow.jobs, shown_handoffs(workflow.handoffs)
    entries, exits = handoffs.entries, handoffs.exits
    single = len(jobs) == 1
    depth = column_depths(jobs)
    column_count = max(depth.values()) + 1
    layout = _Layout(page_id, jobs, workflow.job_os, depth, handoffs, open_cards=single)
    cards = [_job_card(ctx, links, layout, job_id) for job_id in jobs]

    columns: list[GraphColumn] = []
    widths: list[str] = []
    if entries:
        columns.append(GraphColumn(terminals=_terminals(TerminalSide.IN, entries)))
        widths.append("var(--term-w)")
    for column in range(column_count):
        columns.append(GraphColumn(cards=tuple(c for c in cards if c.column == column)))
        widths.append("var(--job-w)")
    if exits:
        columns.append(GraphColumn(terminals=_terminals(TerminalSide.OUT, exits)))
        widths.append("var(--term-w)")

    direct = [(n, c.id) for c in cards for n in c.drawn_needs]
    indirect = [(n, c.id) for c in cards for n in c.indirect_needs]
    drawn = direct + indirect
    skipped = sum(1 for before, after in drawn if depth[after] - depth[before] > 1)
    bottom_lanes = sum(1 for t in exits if depth[t.job] < column_count - 1) + sum(
        1 for t in entries if depth[t.job] > 0
    )
    return GraphBody(
        legend=_legend(jobs, workflow.job_os, handoffs, bool(direct), bool(indirect)),
        columns=tuple(columns),
        columns_css=" ".join(widths),
        job_width=job_width(jobs),
        pad_top=BASE_PADDING + skipped * LANE_HEIGHT,
        pad_bottom=BASE_PADDING + bottom_lanes * TERMINAL_LANE_HEIGHT,
        expand_all=not single and any("uses" not in mapping(j) for j in jobs.values()),
        caption=_caption(
            single,
            _Counts(
                len(jobs),
                column_count,
                len(direct),
                len(indirect),
                skipped,
                len(entries),
                len(exits),
                sum(row.uncertain for row in entries),
                sum(row.uncertain for row in exits),
                _possible_edges(handoffs),
            ),
        ),
        geometry=geometry_css(),
        order_label="; ".join(_order_entry(job_id, job) for job_id, job in jobs.items()),
        data_json=_data_json(ctx, links, handoffs),
    )
