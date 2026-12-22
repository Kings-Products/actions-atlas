"""Writes the whole site: catalog, one page per action and one per workflow, and the assets."""

from __future__ import annotations

import shutil
from pathlib import Path

from jinja2 import Environment

from ..model import Model
from ._action import build_action_page
from ._assets import SITE_JS, resolve_style, write_assets
from ._catalog import build_catalog
from ._context import SiteContext
from ._environment import create_environment
from ._links import INDEX_PATH
from ._options import SiteOptions
from ._sidebar import build_sidebar
from ._views import PageShell
from ._workflow import build_workflow_page

_OWNED_PATHS = ("actions", "workflows", "assets", INDEX_PATH)


class _SiteWriter:
    """Renders pages of one build into the output folder."""

    def __init__(self, ctx: SiteContext, output: Path, stylesheets: list[str]) -> None:
        self._ctx = ctx
        self._output = output
        self._stylesheets = stylesheets
        self._env: Environment = create_environment()
        self.written: list[str] = []

    def write(
        self,
        path: str,
        template: str,
        title: str,
        build_page,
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
        shell = PageShell(
            title=f"{title} — {ctx.site_name}",
            stylesheets=[links.asset(name) for name in self._stylesheets],
            script=links.asset(SITE_JS),
            sidebar=None if ctx.options.embed else build_sidebar(ctx, links, current),
            embed=ctx.options.embed,
        )
        html = self._env.get_template(template).render(shell=shell, page=build_page(links))
        target = self._output / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(html, encoding="utf-8", newline="\n")
        self.written.append(path)


def build_site(
    model: Model, output: Path, options: SiteOptions | None = None, folder_name: str = "site"
) -> list[str]:
    """Generate the site of a model.

    The pages, assets and index of an earlier build in `output` are replaced; other files stay.

    Args:
        model: The read repository.
        output: Folder of the site; created when missing.
        options: What shapes the site.
        folder_name: Name shown when the model does not know the repository name.

    Returns:
        The page paths written, relative to `output`, in the order they were rendered.

    Raises:
        OptionsError: The style option names nothing usable.
    """
    options = options or SiteOptions()
    custom_style = resolve_style(options.style)
    ctx = SiteContext.create(model, options, folder_name)
    _clean(output)
    output.mkdir(parents=True, exist_ok=True)
    (output / ".nojekyll").write_text("", encoding="utf-8")
    writer = _SiteWriter(ctx, output, write_assets(output, custom_style))

    writer.write(
        INDEX_PATH, "catalog.html", "Catalog", lambda links: build_catalog(ctx, links), None
    )
    for key in model.actions:
        page = ctx.pages.action(key)
        writer.write(
            page,
            "action.html",
            key if key != "." else ctx.site_name,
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
    return writer.written


def _clean(output: Path) -> None:
    for name in _OWNED_PATHS:
        path = output / name
        if path.is_dir():
            shutil.rmtree(path)
        elif path.exists():
            path.unlink()
