"""Steps of a composite action."""

from __future__ import annotations

from typing import Any

from ._context import SiteContext, UsesKind
from ._links import PageLinks
from ._text import condition_of, mapping, text_of
from ._views import StepRef, StepRow, StepsBody, StepSub

USES = "uses"
RUN = "run"


def first_line(script: Any) -> str:
    """First line of a `run` script, or an empty string."""
    text = str(script or "").strip()
    return text.splitlines()[0] if text else ""


def uses_ref(ctx: SiteContext, links: PageLinks, uses: str) -> StepRef:
    """A link to the page of a local action or workflow, to GitHub for others, or plain text."""
    target = ctx.resolve_uses(uses)
    if target.kind is UsesKind.ACTION:
        return StepRef(target.target, links.action(target.target))
    if target.kind is UsesKind.WORKFLOW:
        return StepRef(target.target, links.workflow(target.target))
    if target.target:
        return StepRef(uses, target.target, external=True)
    return StepRef(uses)


def _where(ctx: SiteContext, uses: str) -> tuple[str, bool]:
    kind = ctx.resolve_uses(uses)
    if kind.kind is UsesKind.ACTION:
        return "action in this repo", False
    if kind.kind is UsesKind.WORKFLOW:
        return "workflow in this repo", False
    return ("external", True) if kind.target else ("", False)


def step_row(ctx: SiteContext, links: PageLinks, index: int, raw: Any) -> StepRow:
    """One row of the steps list."""
    step = mapping(raw)
    name = text_of(step.get("name"))
    subs: list[StepSub] = []
    where_external = False
    if USES in step:
        uses = str(step[USES])
        ref = uses_ref(ctx, links, uses)
        where, where_external = _where(ctx, uses)
        kind = USES
        if name:
            main = StepRef(name)
            subs.append(StepSub("uses", ref))
        else:
            main = ref
    else:
        kind = RUN
        first = first_line(step.get(RUN))
        main = StepRef(name or first)
        where = "inline script"
        if name and first:
            subs.append(StepSub(first))
    condition = condition_of(step)
    if condition:
        subs.append(StepSub(f"if: {condition}"))
    return StepRow(index, kind, main, tuple(subs), where, where_external)


def steps_body(ctx: SiteContext, links: PageLinks, steps: list[Any]) -> StepsBody:
    """The numbered steps of a composite action."""
    return StepsBody(tuple(step_row(ctx, links, i, s) for i, s in enumerate(steps, start=1)))
