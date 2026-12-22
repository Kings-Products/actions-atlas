"""The job graph of a workflow: columns by `needs` depth, cards, terminals and the legend."""

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any

from markupsafe import Markup, escape

from ..model import Handoff, HandoffKind, Handoffs, RunnerOs
from ._context import SiteContext
from ._links import PageLinks
from ._names import dom_id
from ._runners import job_runner, os_class
from ._steps import first_line
from ._text import as_list, mapping, plural, text_of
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
    Link,
    Terminal,
)

MIN_JOB_WIDTH = 200
MAX_JOB_WIDTH = 320
SINGLE_JOB_WIDTH = 420
CHAR_WIDTH = 8.6
CARD_PADDING = 32
LANE_HEIGHT = 14
BASE_PADDING = 12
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
_OS_LEGEND = (
    ("linux", "Linux", "linux"),
    ("windows", "Windows", "windows"),
    ("macos", "macOS", "macos"),
    ("expr", "Expression", "variable"),
    ("call", "Calls a workflow", "workflow"),
)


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


def _marks(job: dict[str, Any]) -> tuple[JobMark, ...]:
    marks = []
    if job.get("if"):
        marks.append(JobMark("if", f"if: {job['if']}"))
    matrix = mapping(job.get("strategy")).get("matrix")
    if matrix:
        axes = " \u00d7 ".join(k for k in mapping(matrix) if k not in ("include", "exclude"))
        marks.append(JobMark(f"matrix: {axes}" if axes else "matrix", f"matrix: {axes}", axes=True))
    if "uses" in job:
        marks.append(JobMark("calls workflow"))
    return tuple(marks)


def _job_step(links: PageLinks, ctx: SiteContext, card_id: str, index: int, raw: Any) -> JobStep:
    step = mapping(raw)
    name = text_of(step.get("name"))
    condition = str(step["if"]) if step.get("if") else None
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
            receives.append(FlowItem(f"from {edge.producer}", parts))
        if edge.producer == job_id and parts:
            passes_on.append(FlowItem(f"to {edge.consumer}", parts))
    for entry in (e for e in handoffs.entries if e.job == job_id):
        receives.append(
            FlowItem(
                f"from outside · {kind_label(entry.kind)}",
                (FlowPart(kind_icon(entry.kind), entry.name, mono=False),),
                via=via_html(ctx, links, entry.via),
            )
        )
    for leaving in (e for e in handoffs.exits if e.job == job_id):
        where = _KIND_DESTINATION.get(leaving.kind, leaving.kind)
        passes_on.append(
            FlowItem(
                f"out · {where}",
                (FlowPart(kind_icon(leaving.kind), leaving.name),),
                via=via_html(ctx, links, leaving.via),
                condition=leaving.condition,
            )
        )
    return FlowLists(tuple(receives), tuple(passes_on)) if receives or passes_on else None


def _job_card(
    ctx: SiteContext,
    links: PageLinks,
    page_id: str,
    job_id: str,
    jobs: dict[str, Any],
    job_os: Mapping[str, RunnerOs],
    depth: dict[str, int],
    open_: bool,
    handoffs: Handoffs,
) -> JobCard:
    job = mapping(jobs[job_id])
    needs = existing_needs(jobs, job_id)
    card_id = dom_id(page_id, "steps", job_id)
    calls = None
    steps: tuple[JobStep, ...] = ()
    if "uses" in job:
        runner = job_runner(ctx, links, job, job_os[job_id])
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
        os_class=os_class(job, job_os[job_id]),
        runner=job_runner(ctx, links, job, job_os[job_id]),
        marks=_marks(job),
        steps=steps,
        calls=calls,
        open=open_,
        steps_id=card_id,
        step_count=f"{len(steps)} step{'s' if len(steps) != 1 else ''}",
        flow=_flow_lists(ctx, links, job_id, handoffs),
    )


def _terminals(side: str, items: list[Handoff]) -> tuple[Terminal, ...]:
    return tuple(
        Terminal(side, i, t.job, kind_label(t.kind), kind_icon(t.kind), t.name)
        for i, t in enumerate(items)
    )


def _legend(
    jobs: dict[str, Any], job_os: Mapping[str, RunnerOs], handoffs: Handoffs, needs_drawn: bool
) -> tuple[LegendItem, ...]:
    items = []
    classes = {os_class(mapping(j), job_os[job_id]) for job_id, j in jobs.items()}
    for css, label, icon in _OS_LEGEND:
        if css in classes:
            items.append(LegendItem("swatch", label, icon=icon, os_class=css))
    if any(mapping(j).get("if") for j in jobs.values()):
        items.append(LegendItem("mark", "conditional", mark="if"))
    if any(mapping(mapping(j).get("strategy")).get("matrix") for j in jobs.values()):
        items.append(LegendItem("mark", "matrix axes", mark="matrix"))
    if needs_drawn:
        items.append(LegendItem("line", "needs"))
    if any(e.files for e in handoffs.edges):
        items.append(LegendItem("hmark", "file passed on", icon="file"))
    if any(e.values and not e.files for e in handoffs.edges):
        items.append(LegendItem("hmark", "value passed on", icon="value"))
    if handoffs.entries:
        items.append(LegendItem("line", "comes from outside the run", dashed=True))
    if handoffs.exits:
        items.append(LegendItem("line", "leaves the workflow", dashed=True))
    kinds = list(dict.fromkeys(t.kind for t in [*handoffs.entries, *handoffs.exits]))
    items += [LegendItem("swatch", kind_label(k), icon=kind_icon(k)) for k in kinds]
    return tuple(items)


def _caption(
    single: bool, jobs: int, columns: int, edges: int, skipped: int, entries: int, exits: int
) -> Markup:
    if single:
        text = Markup("One job; its steps open in the card.")
    else:
        text = Markup('{} in {} by <span class="id">needs</span> depth · {}').format(
            plural(jobs, "job"),
            plural(columns, "column"),
            plural(edges, "dependency", "dependencies"),
        )
        if skipped:
            text += Markup(", {} routed above the cards, each in its own lane").format(skipped)
        text += "."
    parts = []
    if entries:
        parts.append(f"{entries} file{'s' if entries != 1 else ''} from outside the run")
    if exits:
        parts.append(f"{exits} leaving the workflow")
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


def graph_body(ctx: SiteContext, links: PageLinks, page_id: str, workflow_key: str) -> GraphBody:
    """The graph of a workflow that has at least one job."""
    workflow = ctx.model.workflows[workflow_key]
    jobs, handoffs = workflow.jobs, workflow.handoffs
    entries, exits = handoffs.entries, handoffs.exits
    single = len(jobs) == 1
    depth = column_depths(jobs)
    column_count = max(depth.values()) + 1
    cards = [
        _job_card(ctx, links, page_id, job_id, jobs, workflow.job_os, depth, single, handoffs)
        for job_id in jobs
    ]

    columns: list[GraphColumn] = []
    widths: list[str] = []
    if entries:
        columns.append(GraphColumn(terminals=_terminals("in", entries)))
        widths.append("var(--term-w)")
    for column in range(column_count):
        columns.append(GraphColumn(cards=tuple(c for c in cards if c.column == column)))
        widths.append("var(--job-w)")
    if exits:
        columns.append(GraphColumn(terminals=_terminals("out", exits)))
        widths.append("var(--term-w)")

    drawn = [(n, c.id) for c in cards for n in c.drawn_needs]
    skipped = sum(1 for before, after in drawn if depth[after] - depth[before] > 1)
    bottom_lanes = sum(1 for t in exits if depth[t.job] < column_count - 1) + sum(
        1 for t in entries if depth[t.job] > 0
    )
    return GraphBody(
        legend=_legend(jobs, workflow.job_os, handoffs, bool(drawn)),
        columns=tuple(columns),
        columns_css=" ".join(widths),
        job_width=job_width(jobs),
        pad_top=BASE_PADDING + skipped * LANE_HEIGHT,
        pad_bottom=BASE_PADDING + bottom_lanes * LANE_HEIGHT,
        expand_all=not single and any("uses" not in mapping(j) for j in jobs.values()),
        caption=_caption(
            single, len(jobs), column_count, len(drawn), skipped, len(entries), len(exits)
        ),
        order_label="; ".join(_order_entry(job_id, job) for job_id, job in jobs.items()),
        data_json=_data_json(ctx, links, handoffs),
    )
