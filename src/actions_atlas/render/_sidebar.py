"""The sidebar: actions grouped by folder, then the groups of workflows."""

from __future__ import annotations

import posixpath

from ._context import SiteContext
from ._links import PageLinks
from ._names import ROOT_ACTION_KEY, split_key
from ._views import Sidebar, SidebarFolder, SidebarGroup, SidebarItem


def build_sidebar(ctx: SiteContext, links: PageLinks, current: tuple[str, str] | None) -> Sidebar:
    """The navigation of one page.

    Args:
        ctx: Shared build state.
        links: Link builder of the page.
        current: `("action", key)` or `("workflow", key)` of the page; None for the catalog.
    """
    folders, top_level = ctx.folders, ctx.top_level
    current_folder = (
        f"{posixpath.dirname(current[1])}/" if current and current[0] == "action" else None
    )

    def action_item(key: str) -> SidebarItem:
        short = split_key(key, ctx.site_name)[1]
        full = ctx.site_name if key == ROOT_ACTION_KEY else key
        return SidebarItem(
            name=full.lower(),
            label=short,
            title=full,
            href=links.action(key),
            current=current == ("action", key),
            deprecated=ctx.is_deprecated(key),
        )

    def workflow_item(key: str) -> SidebarItem:
        return SidebarItem(
            name=key.lower(),
            label=key,
            title=key,
            href=links.workflow(key),
            current=current == ("workflow", key),
        )

    sidebar_folders = tuple(
        SidebarFolder(
            id=f"s-folder-{index}",
            label=folder,
            open=folder == current_folder,
            items=tuple(action_item(key) for key in keys),
        )
        for index, (folder, keys) in enumerate(folders.items())
    )
    return Sidebar(
        site_name=ctx.site_name,
        home_href=links.index(),
        version=ctx.model.version,
        with_filter=current is not None,
        folders=sidebar_folders,
        root_actions=tuple(action_item(key) for key in top_level),
        action_count=len(ctx.model.actions),
        workflow_groups=tuple(
            SidebarGroup(group.title, tuple(workflow_item(key) for key in group.keys))
            for group in ctx.workflow_groups
        ),
    )
