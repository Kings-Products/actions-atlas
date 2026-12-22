"""The page of an action."""

from __future__ import annotations

from ..model import ActionType, RefKind
from ._context import SiteContext
from ._links import PageLinks
from ._names import ROOT_ACTION_KEY, split_key
from ._params import inputs_body, outputs_body, requirements_body
from ._refs import see_also_action, used_by
from ._steps import steps_body
from ._text import as_list, is_required, mapping, text_of
from ._usage import action_usage
from ._views import (
    Banner,
    DocPage,
    EntryPointBody,
    Header,
    Link,
    MetaItem,
    Section,
    SectionKind,
    UsageBody,
)

PAGE_ID = "a"
_EYEBROW = {
    ActionType.DOCKER: "Docker action",
    ActionType.NODE: "Node action",
}
_ENTRY_POINT_KEYS = (
    "image",
    "entrypoint",
    "args",
    "pre-entrypoint",
    "post-entrypoint",
    "main",
    "pre",
    "post",
)
_REQUIREMENTS_NOTE = "Provided by the caller besides inputs."
_USAGE_NOTE = "Required inputs are filled; optional inputs are commented with their default."


def _header(ctx: SiteContext, links: PageLinks, key: str) -> Header:
    action = ctx.model.actions[key]
    deprecated = ctx.is_deprecated(key)
    prefix, short = split_key(key, ctx.site_name)
    meta = []
    if ctx.model.version:
        meta.append(MetaItem("Version", text=ctx.model.version))
    coverage = (ctx.options.coverage or {}).get(key)
    if coverage is not None:
        meta.append(MetaItem("Test coverage", text=f"{coverage}%"))
    meta.append(MetaItem("Runs", text=action.using))
    url = ctx.source_url(action.source)
    if url:
        meta.append(MetaItem("View source", link=Link(action.source, url, external=True)))
    eyebrow = _EYEBROW.get(action.type, "Action")
    return Header(
        eyebrow=f"{eyebrow} · Deprecated" if deprecated else eyebrow,
        title=short,
        prefix=prefix,
        deprecated=deprecated,
        abstract=ctx.prose.block(action.description, links, (key,)) if action.description else None,
        meta=tuple(meta),
    )


def _usage_section(ctx: SiteContext, key: str) -> Section:
    blocks = [action_usage(ctx, f"{PAGE_ID}-yaml", "Workflow step", key)]
    replacement = ctx.replacement_of(key) if ctx.is_deprecated(key) else None
    if replacement:
        blocks.append(
            action_usage(ctx, f"{PAGE_ID}-yaml-new", f"Same step with {replacement}", replacement)
        )
    inputs = ctx.model.actions[key].inputs
    return Section(
        f"{PAGE_ID}-usage",
        "Usage",
        SectionKind.USAGE,
        UsageBody(tuple(blocks)),
        note=_USAGE_NOTE if inputs else None,
    )


def _run_section(ctx: SiteContext, links: PageLinks, key: str) -> Section | None:
    runs = ctx.model.actions[key].runs
    steps = as_list(runs.get("steps"))
    if steps:
        return Section(
            f"{PAGE_ID}-steps",
            "Steps",
            SectionKind.STEPS,
            steps_body(ctx, links, steps),
            len(steps),
        )
    rows = tuple(
        (name, ", ".join(map(str, as_list(runs[name]))))
        for name in _ENTRY_POINT_KEYS
        if text_of(runs.get(name)) or isinstance(runs.get(name), list)
    )
    return (
        Section(f"{PAGE_ID}-entry", "Entry point", SectionKind.ENTRY_POINT, EntryPointBody(rows))
        if rows
        else None
    )


def _sections(ctx: SiteContext, links: PageLinks, key: str) -> tuple[Section, ...]:
    action = ctx.model.actions[key]
    sections = [_usage_section(ctx, key)]
    inputs = mapping(action.inputs)
    if inputs:
        note = (
            None
            if any(is_required(mapping(s)) for s in inputs.values())
            else "All inputs are optional."
        )
        sections.append(
            Section(
                f"{PAGE_ID}-inputs",
                "Inputs",
                SectionKind.INPUTS,
                inputs_body(ctx, PAGE_ID, inputs, False, links, key),
                len(inputs),
                note,
            )
        )
    if action.outputs:
        sections.append(
            Section(
                f"{PAGE_ID}-outputs",
                "Outputs",
                SectionKind.OUTPUTS,
                outputs_body(ctx, PAGE_ID, action.outputs, links, key),
                len(action.outputs),
            )
        )
    if action.requirements:
        sections.append(
            Section(
                f"{PAGE_ID}-requirements",
                "Requirements",
                SectionKind.REQUIREMENTS,
                requirements_body(ctx, PAGE_ID, action.requirements, links, key),
                len(action.requirements),
                _REQUIREMENTS_NOTE,
            )
        )
    run_section = _run_section(ctx, links, key)
    if run_section:
        sections.append(run_section)
    users = used_by(ctx, links, RefKind.ACTION, key)
    if users:
        sections.append(
            Section(f"{PAGE_ID}-used", "Used by", SectionKind.REFS, users, len(users.rows))
        )
    related = see_also_action(ctx, links, key)
    if related:
        sections.append(Section(f"{PAGE_ID}-see", "See Also", SectionKind.REFS, related))
    return tuple(sections)


def _banner(ctx: SiteContext, links: PageLinks, key: str) -> Banner | None:
    if not ctx.is_deprecated(key):
        return None
    replacement = ctx.replacement_of(key)
    if replacement:
        return Banner(target=replacement, href=links.action(replacement))
    description = ctx.model.actions[key].description or ""
    return Banner(message=ctx.prose.inline(description, links, (key,)))


def build_action_page(ctx: SiteContext, links: PageLinks, key: str) -> DocPage:
    """The page of one action, from its header to the lists of related pages."""
    _, short = split_key(key, ctx.site_name)
    return DocPage(
        title=short if key == ROOT_ACTION_KEY else key,
        header=_header(ctx, links, key),
        sections=_sections(ctx, links, key),
        banner=_banner(ctx, links, key),
    )
