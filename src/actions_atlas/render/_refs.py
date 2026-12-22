"""The "Used by" and "See also" lists."""

from __future__ import annotations

import posixpath

from .._references import Reference
from ..model import RefKind
from ._context import SiteContext
from ._links import PageLinks
from ._names import ROOT_ACTION_KEY
from ._views import RefList, RefRow

ACTION_LABEL = "Action"
WORKFLOW_LABEL = "Workflow"


def _action_row(links: PageLinks, key: str) -> RefRow:
    return RefRow(ACTION_LABEL, key, links.action(key))


def _workflow_row(links: PageLinks, key: str) -> RefRow:
    return RefRow(WORKFLOW_LABEL, key, links.workflow(key))


def used_by(ctx: SiteContext, links: PageLinks, kind: RefKind, key: str) -> RefList | None:
    """The actions and workflows of this repository that use the given one."""
    users = ctx.model.used_by.get(str(Reference(kind, key)), [])
    rows = []
    for user in map(Reference.parse, users):
        rows.append(
            _action_row(links, user.key)
            if user.kind is RefKind.ACTION
            else _workflow_row(links, user.key)
        )
    return RefList(tuple(rows)) if rows else None


def see_also_action(ctx: SiteContext, links: PageLinks, key: str) -> RefList | None:
    """The replacement of a deprecated action, then its siblings by folder or name family."""
    keys: list[str] = []
    replacement = ctx.replacement_of(key) if ctx.is_deprecated(key) else None
    if replacement:
        keys.append(replacement)
    keys += [k for k in _siblings(ctx, key) if k not in keys]
    return RefList(tuple(_action_row(links, k) for k in keys)) if keys else None


def _siblings(ctx: SiteContext, key: str) -> list[str]:
    if key == ROOT_ACTION_KEY:
        return []
    folder = posixpath.dirname(key)
    if folder:
        return [k for k in ctx.folders[f"{folder}/"] if k != key]
    if "-" not in key:
        return []
    family = [k for k in ctx.top_level if k != key and _in_family(k, "-".join(key.split("-")[:2]))]
    if family:
        return family
    return [k for k in ctx.top_level if k != key and _in_family(k, key.split("-")[0])]


def _in_family(key: str, stem: str) -> bool:
    return key == stem or key.startswith(f"{stem}-")


def see_also_workflow(ctx: SiteContext, links: PageLinks, key: str) -> RefList | None:
    """The workflows whose names share the first word of this one."""
    if "-" not in key:
        return None
    stem = key.split("-")[0]
    rows = [
        _workflow_row(links, other)
        for other in sorted(ctx.model.workflows)
        if other != key and other.startswith(f"{stem}-")
    ]
    return RefList(tuple(rows)) if rows else None
