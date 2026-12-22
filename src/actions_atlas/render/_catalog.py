"""The catalog page: every action and workflow in a searchable list."""

from __future__ import annotations

import re

from ..model import ActionType, WorkflowScope
from ._context import SiteContext, WorkflowGroup
from ._links import PageLinks
from ._names import split_key
from ._text import mapping, plural
from ._views import CatalogGroup, CatalogMark, CatalogPage, CatalogRow, CatalogSection

_WHITESPACE = re.compile(r"\s+")


def _one_line(text: str | None) -> str:
    return _WHITESPACE.sub(" ", (text or "").replace("`", "")).strip()


def _inputs_mark(names: list[str]) -> list[CatalogMark]:
    return [CatalogMark(plural(len(names), "input"))] if names else []


def _action_row(ctx: SiteContext, links: PageLinks, key: str) -> CatalogRow:
    action = ctx.model.actions[key]
    prefix, short = split_key(key, ctx.site_name)
    inputs = list(action.inputs)
    deprecated = ctx.is_deprecated(key)
    replacement = ctx.replacement_of(key) if deprecated else None
    marks = []
    if replacement:
        marks.append(CatalogMark("", deprecated_target=replacement, mono=False))
    elif deprecated:
        marks.append(CatalogMark("Deprecated", mono=False))
    return CatalogRow(
        href=links.action(key),
        key=key,
        prefix=prefix,
        short=short,
        description=_one_line(action.description),
        inputs=" ".join(inputs),
        marks=tuple(marks + _inputs_mark(inputs)),
        deprecated=deprecated,
    )


def _workflow_row(ctx: SiteContext, links: PageLinks, key: str) -> CatalogRow:
    workflow = ctx.model.workflows[key]
    inputs = list(mapping(mapping(mapping(workflow.on).get("workflow_call")).get("inputs")))
    marks = (
        []
        if workflow.scope == WorkflowScope.SHARED
        else [CatalogMark(", ".join(workflow.triggers))]
        if workflow.triggers
        else []
    )
    return CatalogRow(
        href=links.workflow(key),
        key=key,
        prefix="",
        short=key,
        description=_one_line(workflow.leading_comment),
        inputs=" ".join(inputs),
        marks=tuple(marks + _inputs_mark(inputs)),
    )


def _actions_section(ctx: SiteContext, links: PageLinks) -> CatalogSection:
    def rows(keys: list[str]) -> tuple[CatalogRow, ...]:
        return tuple(_action_row(ctx, links, key) for key in keys)

    top_label = "Top level" if ctx.folders else ""
    groups = [CatalogGroup(top_label, rows(ctx.top_level))] if ctx.top_level else []
    groups += [CatalogGroup(folder, rows(keys)) for folder, keys in ctx.folders.items()]
    return CatalogSection("c-actions", "Actions", tuple(groups), len(ctx.model.actions))


def _workflows_section(ctx: SiteContext, links: PageLinks, group: WorkflowGroup) -> CatalogSection:
    rows = tuple(_workflow_row(ctx, links, key) for key in group.keys)
    section_id = f"c-{group.title.lower().replace(' ', '-')}"
    return CatalogSection(section_id, group.title, (CatalogGroup("", rows),), len(rows))


def _summary(ctx: SiteContext) -> str:
    actions, workflows = ctx.model.actions, ctx.model.workflows
    parts = []
    if actions:
        every_composite = all(a.type == ActionType.COMPOSITE for a in actions.values())
        noun = "composite action" if every_composite else "action"
        parts.append(plural(len(actions), noun))
    if workflows:
        shared = sum(1 for w in workflows.values() if w.scope == WorkflowScope.SHARED)
        parts.append(f"{plural(len(workflows), 'workflow')} ({shared} shared)")
    if ctx.model.version and parts:
        parts.append(ctx.model.version)
    return " · ".join(parts)


def build_catalog(ctx: SiteContext, links: PageLinks) -> CatalogPage:
    """The catalog: actions by folder, then workflows by group; an empty section is left out."""
    sections = []
    if ctx.model.actions:
        sections.append(_actions_section(ctx, links))
    sections += [_workflows_section(ctx, links, group) for group in ctx.workflow_groups]
    return CatalogPage(
        ctx.site_name, _summary(ctx), tuple(sections), item_count=sum(s.count for s in sections)
    )
