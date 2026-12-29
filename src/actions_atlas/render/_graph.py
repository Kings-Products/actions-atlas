"""The job graph of a workflow: its cards, edges and ports, drawn by yaml2flow, and its caption."""

from __future__ import annotations

import re
from dataclasses import dataclass, replace
from functools import cache
from typing import Any

from markupsafe import Markup
from yaml2flow import (
    Card,
    Detail,
    Edge,
    Flow,
    HeadLine,
    Kind,
    Labels,
    LineStyle,
    Options,
    Part,
    Port,
    PortSide,
    Step,
    Tag,
    Tone,
    Value,
    render,
)

from ..model import Handoff, HandoffKind, Handoffs, RunnerOs
from ._context import SiteContext, UsesKind
from ._environment import create_environment
from ._links import PageLinks
from ._names import dom_id
from ._runners import job_runner, os_class
from ._steps import first_line
from ._text import as_list, condition_of, mapping, plural, text_of
from ._views import FlowItem, FlowLists, FlowPart, GraphBody, JobCard, JobStep, Runner

MIN_CARD_WIDTH = 200
MAX_CARD_WIDTH = 320
SINGLE_CARD_WIDTH = 420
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
_GUESS_NOTE = (
    "Only a possibility: the name or the run depends on a value known only when the workflow runs."
)
_FILES_NOTE = (Part("Files travel as artifacts inside this run."),)
_VALUES_NOTE = (
    Part("Values are job outputs read through "),
    Part("needs", code=True),
    Part("."),
)
# The border of a card and its legend entry, by the system the job runs on.
_OS_STYLE = {
    "linux": (Tone.AMBER, "Linux"),
    "windows": (Tone.BLUE, "Windows"),
    "macos": (Tone.SLATE, "macOS"),
    "expr": (Tone.DASHED, "Expression"),
    "call": (Tone.ACCENT, "Calls a workflow"),
}
_FILE = Kind("file", "file passed on", "file", large=True, word="file")
_VALUE = Kind("output", "value passed on", "value", word="value")
_LABELS = Labels(
    after="needs",
    dotted="passed on past a job in between",
    port_in="comes from outside the run",
    port_out="leaves the workflow",
    uncertain="only a possibility: it depends on a value known when the workflow runs",
    needs="needs",
    cycle="",
    receives="from {card}",
    passes="to {card}",
    from_outside="from outside · {kind}",
    out="out · {kind}",
    used_by="Used by job",
    leaves_from="Leaves from job",
    uncertain_note=_GUESS_NOTE,
    said_value="{kind} {value}",
    view_name="Job graph; scrolls sideways when wider than the page",
)
# Legend entries that keep this order, whichever job or edge shows them first.
_LEGEND_ORDER = (
    *(legend for _, legend in _OS_STYLE.values()),
    "conditional",
    "matrix axes",
    _FILE.label,
    _VALUE.label,
)
# The icons of the site that a graph shows; they replace those of the library.
_ICON_NAMES = (
    "minus",
    "plus",
    "fit",
    "chevron",
    "close",
    "value",
    "file",
    "box",
    "tag",
    "globe",
    "linux",
    "windows",
    "macos",
    "variable",
    "workflow",
    "arrow",
)
_JOB_ID = re.compile(r"[A-Za-z0-9_-]+")
_SYMBOL = re.compile(r'<symbol id="i-([\w-]+)" viewBox="0 0 24 24">(.*?)</symbol>')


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


def via_html(ctx: SiteContext, links: PageLinks, via: str) -> Markup:
    """Where a handoff happens: this job, a local action or a called workflow."""
    if via == "step":
        return Markup("a step of this job")
    if via.startswith("workflow "):
        name = via.split(" ", 1)[1]
        if ctx.pages.has_workflow(name):
            return Markup("workflow {}").format(ctx.prose.link(name, links.workflow(name)))
    elif ctx.pages.has_action(via):
        return Markup("action {}").format(ctx.prose.link(via, links.action(via)))
    return ctx.prose.text(via)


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


def _possible_edges(handoffs: Handoffs) -> int:
    """How many edges that carry a file or a value rest on a guess."""
    return sum(1 for edge in handoffs.edges if edge.uncertain and (edge.files or edge.values))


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


@cache
def _icons() -> dict[str, str]:
    """The symbols of the sprite of the site, which is the one place icons are drawn."""
    sprite = create_environment().get_template("partials/icons.html").module.sprite()
    found = dict(_SYMBOL.findall(str(sprite)))
    return {name: found[name] for name in _ICON_NAMES}


def _job_step(links: PageLinks, ctx: SiteContext, index: int, raw: Any) -> JobStep:
    step = mapping(raw)
    name = text_of(step.get("name"))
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
    return JobStep(index, label, href, sub, kind, condition_of(step))


def _job_card(
    ctx: SiteContext, links: PageLinks, job_id: str, job: dict[str, Any], handoffs: Handoffs
) -> JobCard:
    """What the Markdown copy of a page tells about a job, besides its facts."""
    steps: tuple[JobStep, ...] = ()
    if "uses" not in job:
        steps = tuple(
            _job_step(links, ctx, i, s) for i, s in enumerate(as_list(job.get("steps")), 1)
        )
    return JobCard(
        id=job_id,
        is_call="uses" in job,
        steps=steps,
        flow=_flow_lists(ctx, links, job_id, handoffs),
    )


def _tags(ctx: SiteContext, job: dict[str, Any]) -> tuple[Tag, ...]:
    tags = []
    condition = condition_of(job)
    if condition:
        tags.append(Tag("if", "conditional", f"if: {condition}"))
    matrix = mapping(job.get("strategy")).get("matrix")
    if matrix:
        axes = " \u00d7 ".join(k for k in mapping(matrix) if k not in ("include", "exclude"))
        text = f"matrix: {axes}" if axes else "matrix"
        tags.append(Tag(text, "matrix axes", f"matrix: {axes}", sample="matrix"))
    if "uses" in job:
        kind = ctx.resolve_uses(job["uses"]).kind
        tags.append(Tag("calls action" if kind is UsesKind.ACTION else "calls workflow", ""))
    return tuple(tags)


def _head_line(runner: Runner | None, css: str) -> HeadLine | None:
    if runner is None:
        return None
    tone, legend = _OS_STYLE.get(css, (Tone.PLAIN, ""))
    return HeadLine(runner.label, runner.icon, tone, legend=legend, tooltip=runner.title)


def _step(step: JobStep) -> Step:
    uses = None
    if step.sub:
        uses = Part(step.sub, code=True)
    elif step.kind:
        uses = Part(step.kind)
    tags = ()
    if step.condition:
        label = f"Condition of step {step.index}"
        tags = (Tag("if", "", f"if: {step.condition}", expands=True, name=label),)
    return Step(step.label, uses, tags, href=step.href)


def _card(
    ctx: SiteContext,
    links: PageLinks,
    job: dict[str, Any],
    system: RunnerOs,
    told: JobCard,
    steps_id: str,
) -> Card:
    """The card of a job in the drawing."""
    runner = job_runner(ctx, links, job, system)
    href = runner.href if told.is_call and runner else None
    return Card(
        key=told.id,
        title=told.id,
        tags=_tags(ctx, job),
        steps=tuple(map(_step, told.steps)),
        line=_head_line(runner, os_class(job, system)),
        # A job that calls a reusable workflow links to it instead of listing steps.
        href=href,
        link_name=f"Job {told.id}: opens the {runner.noun} {runner.label}" if href else "",
        steps_id=steps_id,
        count_empty=not told.is_call,
    )


def _steps_id(page_id: str, job_id: str) -> str:
    """The id of the step list of a job, or empty when GitHub would refuse the job id."""
    return dom_id(page_id, "steps", job_id) if _JOB_ID.fullmatch(job_id) else ""


def _needs_pairs(jobs: dict[str, Any]) -> list[tuple[str, str]]:
    return [(n, job_id) for job_id in jobs for n in dict.fromkeys(existing_needs(jobs, job_id))]


def _indirect_pairs(
    jobs: dict[str, Any], handoffs: Handoffs, depth: dict[str, int]
) -> list[tuple[str, str]]:
    """Hand-overs from a job further back that is not among the `needs` of the one that takes it."""
    return [
        (producer, job_id)
        for job_id in jobs
        for producer in indirect_producers(handoffs, job_id, existing_needs(jobs, job_id))
        if producer in depth and depth[producer] < depth[job_id]
    ]


def _edges(
    needs: list[tuple[str, str]],
    indirect: list[tuple[str, str]],
    handoffs: Handoffs,
    jobs: list[str],
) -> tuple[Edge, ...]:
    carried = {(edge.producer, edge.consumer): edge for edge in handoffs.edges}
    drawn = [(pair, LineStyle.SOLID) for pair in needs]
    drawn += [(pair, LineStyle.DOTTED) for pair in indirect]
    # The drawing lists what a job passes on in the order of the edges, so they go by the job that
    # takes them, as the Markdown copy does.
    drawn.sort(key=lambda item: jobs.index(item[0][1]))
    edges = []
    for (source, target), line in drawn:
        found = carried.get((source, target))
        values: tuple[Value, ...] = ()
        if found:
            values = tuple(Value(f, _FILE) for f in found.files)
            values += tuple(Value(v, _VALUE) for v in found.values)
        uncertain = bool(found and found.uncertain)
        aside: tuple[tuple[Part, ...], ...] = ()
        if values:
            aside = (_FILES_NOTE if found.files else _VALUES_NOTE,)
        edges.append(Edge(source, target, values, line, uncertain, aside=aside))
    return tuple(edges)


def _via_parts(ctx: SiteContext, links: PageLinks, via: str) -> tuple[Part, ...]:
    """Where a handoff happens, as `via_html` says it, with the name as the link."""
    if via == "step":
        return (Part("a step of this job"),)
    if via.startswith("workflow "):
        name = via.split(" ", 1)[1]
        if ctx.pages.has_workflow(name):
            return (Part("workflow "), Part(name, links.workflow(name)))
    elif ctx.pages.has_action(via):
        return (Part("action "), Part(via, links.action(via)))
    return (Part(via),)


def _port(ctx: SiteContext, links: PageLinks, side: PortSide, row: Handoff) -> Port:
    label = kind_label(row.kind)
    entering = side is PortSide.IN
    said = note = ""
    if entering:
        heading = f"{'may come from outside' if row.uncertain else 'from outside'} · {label}"
        said = _MAY_ENTER if row.uncertain else ""
    elif row.uncertain:
        said = may_leave(row.kind)
        heading = f"out · {said}"
    else:
        heading = f"out · {_KIND_DESTINATION.get(row.kind, row.kind)}"
    if not entering and row.kind == HandoffKind.RUN_ARTIFACT:
        note = (
            "May be kept in the run. No job in this workflow is sure to download it."
            if row.uncertain
            else "Kept in the run. No job in this workflow downloads it."
        )
    via = _via_parts(ctx, links, row.via)
    details = [Detail("Via", via)]
    under = [(Part(f"via {via[0].text}", via[0].href), *via[1:])]
    if row.condition:
        details.append(Detail("Only when", (Part(f"if: {row.condition}", code=True),)))
        under.append((Part(f"if: {row.condition}"),))
    icon = kind_icon(row.kind)
    return Port(
        card=row.job,
        side=side,
        name=row.name,
        kind=Kind(str(row.kind), label, icon),
        uncertain=row.uncertain,
        details=tuple(details),
        note=note,
        fact=Detail(
            heading,
            # The name of what leaves reads as code, as the values of an edge do.
            (Part(row.name, code=not entering, icon=icon),),
            _LABELS.uncertain_mark if row.uncertain else "",
            tuple(under),
        ),
        name_note=said,
    )


def _order_entry(job_id: str, job: Any) -> str:
    needs = ", ".join(map(str, as_list(mapping(job).get("needs"))))
    return f"{job_id} (needs {needs or 'nothing'})"


def graph_body(ctx: SiteContext, links: PageLinks, page_id: str, workflow_key: str) -> GraphBody:
    """The graph of a workflow that has at least one job."""
    workflow = ctx.model.workflows[workflow_key]
    jobs, handoffs = workflow.jobs, shown_handoffs(workflow.handoffs)
    single = len(jobs) == 1
    depth = column_depths(jobs)
    told = tuple(_job_card(ctx, links, i, mapping(job), handoffs) for i, job in jobs.items())
    needs = _needs_pairs(jobs)
    indirect = _indirect_pairs(jobs, handoffs, depth)
    flow = Flow(
        cards=tuple(
            _card(
                ctx,
                links,
                mapping(jobs[card.id]),
                workflow.job_os[card.id],
                card,
                _steps_id(page_id, card.id),
            )
            for card in told
        ),
        edges=_edges(needs, indirect, handoffs, list(jobs)),
        ports=(
            *(_port(ctx, links, PortSide.IN, row) for row in handoffs.entries),
            *(_port(ctx, links, PortSide.OUT, row) for row in handoffs.exits),
        ),
        icons=_icons(),
        labels=replace(
            _LABELS,
            drawing_name="Jobs in execution order: "
            + "; ".join(_order_entry(job_id, job) for job_id, job in jobs.items()),
        ),
    )
    options = Options(
        open=single,
        min_width=MIN_CARD_WIDTH,
        max_width=MAX_CARD_WIDTH,
        single_width=SINGLE_CARD_WIDTH,
        expand_all=not single,
        blocks=True,
        own_lanes=True,
        flip_popover=True,
        stacked_facts=True,
        code_titles=True,
        legend_order=_LEGEND_ORDER,
        scroll_icon="arrow",
        turn_at_target=True,
        style_hooks=True,
        print_drawing=True,
    )
    direct = [(before, after) for before, after in needs if depth[before] < depth[after]]
    skipped = sum(1 for before, after in direct + indirect if depth[after] - depth[before] > 1)
    counts = _Counts(
        len(jobs),
        max(depth.values()) + 1,
        len(direct),
        len(indirect),
        skipped,
        len(handoffs.entries),
        len(handoffs.exits),
        sum(row.uncertain for row in handoffs.entries),
        sum(row.uncertain for row in handoffs.exits),
        _possible_edges(handoffs),
    )
    return GraphBody(
        drawing=render(flow, prefix=f"{page_id}-graph", options=options).drawing,
        caption=_caption(single, counts),
        cards=told,
    )
