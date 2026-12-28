"""The groups of pages as a menu of the host site, in its markup or as data."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from html import escape

from .._rules import HostConfig
from ._context import SiteContext
from ._links import INDEX_PATH, PageLinks
from ._names import ROOT_ACTION_KEY

MENU_PATH = "menu.json"
# Themes that number the depth of a menu entry (`toctree-l1`) need the number of the new depth.
_LEVEL = re.compile(r"(?<=-l)(\d)$")


@dataclass(frozen=True)
class MenuEntry:
    """One link of the menu."""

    label: str
    href: str
    current: bool = False


@dataclass(frozen=True)
class MenuGroup:
    """A titled list of entries; its link opens its part of the catalog."""

    label: str
    href: str
    entries: tuple[MenuEntry, ...]


@dataclass(frozen=True)
class MenuClasses:
    """The classes copied from the host's menu at the place the groups are added.

    Attributes:
        list_class: Of the list that holds the entry the groups go under.
        item: Of a list item next to it, without the marks of the current page.
        link: Of the link in that item, without the marks.
        current_item: The marks of the current page on a list item.
        current_link: The marks of the current page on a link.
    """

    list_class: tuple[str, ...] = ()
    item: tuple[str, ...] = ()
    link: tuple[str, ...] = ()
    current_item: tuple[str, ...] = ()
    current_link: tuple[str, ...] = ()


def menu_groups(ctx: SiteContext, links: PageLinks, current: str) -> tuple[MenuGroup, ...]:
    """The actions and each group of workflows, in the order of the catalog.

    Args:
        ctx: Shared build state.
        links: Link builder of the page that shows the menu.
        current: Path of that page inside the site.
    """
    groups = []
    keys = [*ctx.top_level, *(key for folder in ctx.folders.values() for key in folder)]
    if keys:
        entries = tuple(
            MenuEntry(
                ctx.site_name if key == ROOT_ACTION_KEY else key,
                links.action(key),
                ctx.pages.action(key) == current,
            )
            for key in keys
        )
        groups.append(MenuGroup("Actions", f"{links.index()}#c-actions", entries))
    for group in ctx.workflow_groups:
        entries = tuple(
            MenuEntry(key, links.workflow(key), ctx.pages.workflow(key) == current)
            for key in group.keys
        )
        groups.append(MenuGroup(group.title, f"{links.index()}#{group.id}", entries))
    return tuple(groups)


def menu_html(
    groups: tuple[MenuGroup, ...], host: HostConfig, classes: MenuClasses | None = None
) -> str:
    """The groups as markup: the configured templates, else nested lists.

    Args:
        groups: What `menu_groups` returned.
        host: Templates and the class of the current entry.
        classes: Classes copied from the host's menu, when the groups go inside it.
    """
    classes = classes or MenuClasses()
    body = "".join(_group(group, host, classes) for group in groups)
    if host.group:
        return body
    return f"<ul{_class(classes.list_class)}>\n{body}</ul>\n"


def menu_json(ctx: SiteContext) -> str:
    """The menu as data, with links as seen from the site folder."""
    links = ctx.links(INDEX_PATH)
    data = {
        "catalog": links.index(),
        "groups": [
            {
                "label": group.label,
                "url": group.href,
                "items": [{"label": e.label, "url": e.href} for e in group.entries],
            }
            for group in menu_groups(ctx, links, INDEX_PATH)
        ],
    }
    return json.dumps(data, indent=1, ensure_ascii=False) + "\n"


def _group(group: MenuGroup, host: HostConfig, classes: MenuClasses) -> str:
    open_group = any(entry.current for entry in group.entries)
    items = "".join(_entry(entry, host, classes) for entry in group.entries)
    if host.group:
        return _fill(
            host.group,
            label=escape(group.label),
            href=escape(group.href),
            items=items,
            **{"class": host.current if open_group else "", "aria": ""},
        )
    item = _deeper(classes.item, 1) + (classes.current_item if open_group else ())
    return (
        f"<li{_class(item)}><a{_class(_deeper(classes.link, 1))} "
        f'href="{escape(group.href)}">{escape(group.label)}</a>\n'
        f"<ul{_class(classes.list_class)}>\n{items}</ul></li>\n"
    )


def _entry(entry: MenuEntry, host: HostConfig, classes: MenuClasses) -> str:
    aria = ' aria-current="page"' if entry.current else ""
    if host.item:
        return _fill(
            host.item,
            label=escape(entry.label),
            href=escape(entry.href),
            aria=aria,
            **{"class": host.current if entry.current else ""},
        )
    item = _deeper(classes.item, 2)
    link = _deeper(classes.link, 2)
    if entry.current:
        item += classes.current_item or (host.current,)
        link += classes.current_link
    return (
        f'<li{_class(item)}><a{_class(link)} href="{escape(entry.href)}"{aria}>'
        f"{escape(entry.label)}</a></li>\n"
    )


def _fill(template: str, **values: str) -> str:
    """Replace `{name}` in one pass, so a value that holds a brace is not filled again."""
    names = "|".join(values)
    return re.sub(rf"\{{({names})\}}", lambda found: values[found.group(1)], template) + "\n"


def _class(names: tuple[str, ...]) -> str:
    return f' class="{escape(" ".join(dict.fromkeys(names)))}"' if names else ""


def _deeper(names: tuple[str, ...], levels: int) -> tuple[str, ...]:
    return tuple(_LEVEL.sub(lambda m: str(int(m.group()) + levels), name) for name in names)
