"""Writes the whole site: the HTML pages, the assets and the Markdown files for AI readers."""

from __future__ import annotations

import re
import tempfile
from collections.abc import Callable, Iterable
from dataclasses import replace
from html import escape, unescape
from pathlib import Path

from jinja2 import Environment

from ..model import Model
from ._action import build_action_page
from ._assets import FAVICON, SITE_JS, resolve_style, write_assets
from ._catalog import build_catalog
from ._context import SiteContext
from ._environment import create_environment
from ._host import HostPage, PageContent
from ._links import INDEX_PATH, PageLinks, markdown_path
from ._llms import FULL_PATH, INDEX_TEXT_PATH, write_llms
from ._menu import MENU_PATH, menu_groups, menu_html, menu_json
from ._names import ROOT_ACTION_KEY
from ._options import SiteOptions
from ._output import prepare_output, publish
from ._sidebar import build_sidebar
from ._views import CatalogPage, DocPage, LlmsLinks, PageShell
from ._workflow import build_workflow_page


class _SiteWriter:
    """Renders pages of one build into the output folder."""

    def __init__(
        self,
        ctx: SiteContext,
        output: Path,
        stylesheets: list[str],
        host: HostPage | None,
        destination: Path,
    ) -> None:
        """Keep what every page shares.

        Args:
            ctx: Shared build state.
            output: Folder the pages are written to.
            stylesheets: Names of the sheets to load.
            host: The page to render into, or None for a site of its own.
            destination: Folder the site is published to, which URLs of the host page depend on.
        """
        self._ctx = ctx
        self._output = output
        self._stylesheets = stylesheets
        self._host = host
        self._destination = destination
        self._place = host.menu_place() if host and not host.has_menu_marker else None
        self._env: Environment = create_environment()
        self.written: list[str] = []

    def write(
        self,
        path: str,
        template: str,
        title: str,
        build_page: Callable[[PageLinks], CatalogPage | DocPage],
        current: tuple[str, str] | None,
    ) -> None:
        """Render one page.

        Args:
            path: Page path relative to the site folder.
            template: Template file name.
            title: Name shown in the browser tab, before the site name.
            build_page: Callable that takes the page's link builder and returns the page data.
            current: Kind and key of the page for the sidebar, or None for the catalog.
        """
        ctx = self._ctx
        links = ctx.links(path)
        llms = None
        if ctx.options.llms:
            llms = LlmsLinks(
                index=links.to(INDEX_TEXT_PATH),
                full=links.to(FULL_PATH),
                page=links.to(markdown_path(path)),
            )
        shell = PageShell(
            title=f"{title} — {ctx.site_name}",
            stylesheets=[links.asset(name) for name in self._stylesheets],
            script=links.asset(SITE_JS),
            icon=links.asset(FAVICON),
            sidebar=None if ctx.options.embed else build_sidebar(ctx, links, current),
            embed=ctx.options.embed,
            llms=llms,
            layout="fragment.html" if self._host else "base.html",
        )
        page = build_page(links)
        html = self._env.get_template(template).render(shell=shell, page=page)
        if self._host:
            html = self._into_host(path, title, page, shell, html, links)
        target = self._output / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(html, encoding="utf-8", newline="\n")
        self.written.append(path)

    def _into_host(
        self,
        path: str,
        title: str,
        page: CatalogPage | DocPage,
        shell: PageShell,
        content: str,
        links: PageLinks,
    ) -> str:
        """The host page with this page in it; the catalog keeps the host's own title."""
        summary = page.summary if isinstance(page, CatalogPage) else page.header.abstract
        head = []
        if shell.llms:
            head += [
                f'<link rel="describedby" href="{escape(shell.llms.index)}">',
                f'<link rel="alternate" type="text/markdown" href="{escape(shell.llms.page)}">',
            ]
        head += [f'<link rel="stylesheet" href="{escape(href)}">' for href in shell.stylesheets]
        document = PageContent(
            path=path,
            content=content,
            title=None if path == INDEX_PATH else title,
            description=_plain_text(summary) or None,
            head="".join(f"{line}\n" for line in head),
        )
        menu = None
        if self._host.has_menu_marker or self._place:
            menu = menu_html(
                menu_groups(self._ctx, links, path),
                self._ctx.options.host,
                self._place.classes if self._place else None,
            )
        return self._host.render(document, self._destination, menu, self._place)


def _plain_text(value: object) -> str:
    """A summary or an abstract, which may hold markup, as one line of text."""
    return " ".join(unescape(re.sub(r"<[^>]*>", "", str(value or ""))).split())


def build_site(
    model: Model,
    output: Path,
    options: SiteOptions | None = None,
    folder_name: str = "site",
    source_root: Path | None = None,
    read_files: Iterable[Path] = (),
    notes: list[str] | None = None,
) -> list[str]:
    """Generate the site of a model.

    The site is rendered in a temporary folder and only then copied to `output`, so a failure
    leaves an earlier site untouched. A rebuild removes exactly the files its predecessor listed
    in `.actions-atlas.json`; any other file of the folder stays.

    Args:
        model: The read repository.
        output: Folder of the site; created when missing. It must be empty or hold an earlier
            build.
        options: What shapes the site.
        folder_name: Name shown when the model does not know the repository name.
        source_root: The repository folder that was read; the output may not be it or a parent.
        read_files: Other files the build read (rules, coverage); the output may not contain them.
        notes: When given, receives what the reader should know about a build that succeeded.

    Returns:
        The HTML page paths written, relative to `output`, in the order they were rendered.

    Raises:
        OptionsError: The style or host page option names nothing usable, or `output` cannot
            receive a site.
    """
    options = options or SiteOptions()
    custom_style = resolve_style(options.style)
    host = None
    if options.host_page:
        # Read before anything is published: the catalog may be written over this very file.
        host = HostPage.read(options.host_page)
        host.check_output(output)
        options = replace(options, embed=True)
    sources = [source_root / path for path in _source_paths(model)] if source_root else []
    previous = prepare_output(output, source_root, [*sources, *read_files], options.host_page)
    ctx = SiteContext.create(model, options, folder_name)
    with tempfile.TemporaryDirectory(prefix="actions-atlas-") as tmp:
        staged = Path(tmp)
        written = _render(ctx, staged, custom_style, host, output)
        publish(output, staged, previous, options.host_page)
    if host and notes is not None:
        notes.extend(_host_notes(host, output))
    return written


def _host_notes(host: HostPage, output: Path) -> list[str]:
    """What the reader should know about a build into a host page."""
    notes = []
    if host.path == output.resolve() / INDEX_PATH:
        notes.append(
            f"the host page {host.path} was replaced by the catalog; build your site again "
            "before the next build"
        )
    if not host.has_menu_marker and not host.menu_place():
        notes.append(
            "no menu added: the host page has neither a <!-- actions-atlas:menu --> comment nor "
            "a menu entry that links to itself; the catalog is the way in"
        )
    if unlayerable := host.unlayerable():
        notes.append(
            f"the style sheets of the host page stay outside a cascade layer, because of "
            f"{unlayerable}; some of their rules may restyle the reference"
        )
    return notes


def _source_paths(model: Model) -> list[str]:
    """Repository-relative paths of every file the reader opened."""
    return [
        *(action.source for action in model.actions.values()),
        *(workflow.source for workflow in model.workflows.values()),
        *(item.path for item in model.skipped),
    ]


def _render(
    ctx: SiteContext,
    staged: Path,
    custom_style: Path | None,
    host: HostPage | None,
    output: Path,
) -> list[str]:
    """Write the pages and assets into `staged`; return the page paths."""
    model = ctx.model
    (staged / ".nojekyll").write_text("", encoding="utf-8")
    theme = ctx.options.host.theme if host else None
    layered = host is None or host.unlayerable() is None
    sheets = write_assets(staged, custom_style, theme, layered)
    writer = _SiteWriter(ctx, staged, sheets, host, output)
    writer.write(
        INDEX_PATH, "catalog.html", "Catalog", lambda links: build_catalog(ctx, links), None
    )
    for key in model.actions:
        page = ctx.pages.action(key)
        writer.write(
            page,
            "action.html",
            key if key != ROOT_ACTION_KEY else ctx.site_name,
            lambda links, key=key: build_action_page(ctx, links, key),
            ("action", key),
        )
    for key in model.workflows:
        writer.write(
            ctx.pages.workflow(key),
            "workflow.html",
            key,
            lambda links, key=key: build_workflow_page(ctx, links, key),
            ("workflow", key),
        )
    if host:
        (staged / MENU_PATH).write_text(menu_json(ctx), encoding="utf-8", newline="\n")
    if ctx.options.llms:
        write_llms(ctx, staged)
    return writer.written
