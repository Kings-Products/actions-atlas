"""The page of a workflow."""

from __future__ import annotations

from ..model import RefKind, Workflow
from ._context import SiteContext
from ._graph import graph_body
from ._jobs import jobs_body
from ._links import PageLinks
from ._params import inputs_body, outputs_body, secrets_body
from ._refs import see_also_workflow, used_by
from ._runners import runner_icons
from ._text import is_required, mapping
from ._usage import permission_tags, permission_union, workflow_usage
from ._views import (
    DocPage,
    Header,
    Link,
    MetaItem,
    PermissionsBody,
    Section,
    SectionKind,
    UsageBody,
)

PAGE_ID = "w"
LONG_INPUT_LIST = 15
_USAGE_NOTE = (
    "Required inputs and secrets are filled; optional ones are commented with their default. "
    "Permissions are the union of what the jobs declare."
)


def _header(ctx: SiteContext, links: PageLinks, key: str) -> Header:
    workflow = ctx.model.workflows[key]
    meta = []
    if ctx.model.version:
        meta.append(MetaItem("Version", text=ctx.model.version))
    if workflow.triggers:
        meta.append(MetaItem("Trigger", text=", ".join(workflow.triggers)))
    if workflow.jobs:
        meta.append(MetaItem("Jobs", text=str(len(workflow.jobs))))
        icons = runner_icons(workflow.jobs, workflow.job_os)
        if icons:
            meta.append(MetaItem("Runners", runners=icons))
    url = ctx.source_url(workflow.source)
    if url:
        meta.append(MetaItem("View source", link=Link(workflow.source, url, external=True)))
    comment = workflow.leading_comment
    return Header(
        eyebrow="Reusable workflow" if workflow.reusable else "Workflow",
        title=key,
        abstract=ctx.prose.block(comment, links, set(workflow.jobs)) if comment else None,
        meta=tuple(meta),
    )


def _permissions_section(workflow: Workflow) -> Section | None:
    if workflow.permissions is None:
        return None
    return Section(
        id=f"{PAGE_ID}-perms",
        title="Permissions",
        kind=SectionKind.PERMISSIONS,
        body=PermissionsBody(
            permission_tags(workflow.permissions), permission_tags(permission_union(workflow))
        ),
        note="Each job's own permissions are under Jobs.",
    )


def _parameter_sections(ctx: SiteContext, links: PageLinks, key: str) -> list[Section]:
    workflow = ctx.model.workflows[key]
    call = mapping(mapping(workflow.on).get("workflow_call"))
    inputs, secrets, outputs = (
        mapping(call.get(name)) for name in ("inputs", "secrets", "outputs")
    )
    sections = []
    if inputs:
        note = None
        if len(inputs) > LONG_INPUT_LIST:
            note = "Grouped by shared name prefix; every group shows its count."
        elif not any(is_required(mapping(spec)) for spec in inputs.values()):
            note = "All inputs are optional."
        sections.append(
            Section(
                f"{PAGE_ID}-inputs",
                "Inputs",
                SectionKind.INPUTS,
                inputs_body(ctx, PAGE_ID, inputs, True, links, key),
                len(inputs),
                note,
            )
        )
    if secrets:
        sections.append(
            Section(
                f"{PAGE_ID}-secrets",
                "Secrets",
                SectionKind.SECRETS,
                secrets_body(ctx, PAGE_ID, secrets, links, key),
                len(secrets),
            )
        )
    if outputs:
        sections.append(
            Section(
                f"{PAGE_ID}-outputs",
                "Outputs",
                SectionKind.OUTPUTS,
                outputs_body(ctx, PAGE_ID, outputs, links, key),
                len(outputs),
            )
        )
    return sections


def _sections(ctx: SiteContext, links: PageLinks, key: str) -> tuple[Section, ...]:
    workflow = ctx.model.workflows[key]
    sections = []
    if workflow.reusable:
        usage = workflow_usage(ctx, f"{PAGE_ID}-yaml", key)
        sections.append(
            Section(
                f"{PAGE_ID}-usage",
                "Usage",
                SectionKind.USAGE,
                UsageBody((usage,)),
                note=_USAGE_NOTE,
            )
        )
    if workflow.jobs:
        single = len(workflow.jobs) == 1
        sections.append(
            Section(
                f"{PAGE_ID}-graph",
                "Job" if single else "Graph",
                SectionKind.GRAPH,
                graph_body(ctx, links, PAGE_ID, key),
                len(workflow.jobs),
                wide=True,
            )
        )
        sections.append(
            Section(
                f"{PAGE_ID}-jobs",
                "Jobs",
                SectionKind.JOBS,
                jobs_body(ctx, links, PAGE_ID, workflow.jobs, workflow.job_os),
                len(workflow.jobs),
                "Each job's settings in full: runner, needs, permissions, matrix, condition and "
                "what it passes in with, secrets and outputs. Steps live in the graph.",
            )
        )
    sections += _parameter_sections(ctx, links, key)
    permissions = _permissions_section(workflow)
    if permissions:
        sections.append(permissions)
    users = used_by(ctx, links, RefKind.WORKFLOW, key)
    if users:
        sections.append(
            Section(f"{PAGE_ID}-used", "Used by", SectionKind.REFS, users, len(users.rows))
        )
    related = see_also_workflow(ctx, links, key)
    if related:
        sections.append(Section(f"{PAGE_ID}-see", "See Also", SectionKind.REFS, related))
    return tuple(sections)


def build_workflow_page(ctx: SiteContext, links: PageLinks, key: str) -> DocPage:
    """The page of one workflow, from its header to the lists of related pages."""
    return DocPage(
        title=key,
        header=_header(ctx, links, key),
        sections=_sections(ctx, links, key),
    )
