"""Builds the site into `build/docs-site`.

The pages come from the folder in `DOCS_WIKI`, or from a clone of the published wiki.
"""

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

from . import DocsError, checks
from .wiki import Anchor, Page, convert, navigation, read_sidebar

WIKI_URL = "https://github.com/Kings-Products/actions-atlas.wiki.git"

_DOCS = Path(__file__).resolve().parent
_ROOT = _DOCS.parent
_BUILD = _ROOT / "build"
# Zensical can exit successfully and leave a page empty; building again fills it.
_ATTEMPTS = 3


def _wiki(build: Path) -> Path:
    if local := os.environ.get("DOCS_WIKI"):
        return Path(local).resolve()
    target = build / "wiki"
    shutil.rmtree(target, ignore_errors=True)
    command = ["git", "clone", "--quiet", "--depth=1", WIKI_URL, str(target)]
    if subprocess.run(command, check=False).returncode:
        raise DocsError(f"cloning the wiki failed: {WIKI_URL}")
    return target


def prepare(wiki: Path, build: Path) -> tuple[list[Page], list[Anchor]]:
    """Writes the site sources and the Zensical configuration into `build`.

    Args:
        wiki: Folder of the wiki.
        build: Folder that receives `pages/` and `mkdocs.yml`.

    Returns:
        The pages of the site and their links to headings.

    Raises:
        DocsError: If the sidebar, a listed page or one of its links is wrong, or a page is empty.
    """
    pages = read_sidebar(wiki)
    sources = build / "pages"
    shutil.rmtree(sources, ignore_errors=True)
    shutil.copytree(_DOCS / "assets", sources / "assets")
    shutil.copy(_DOCS / "logo.svg", sources)
    anchors: list[Anchor] = []
    for page in pages:
        text = (wiki / f"{page.name}.md").read_text(encoding="utf-8")
        if not re.search(r"^[^#\s]", text, re.M):
            raise DocsError(f"{page.name}.md has no text")
        converted, found = convert(text, page, pages)
        anchors += found
        target = sources / page.path
        target.parent.mkdir(exist_ok=True)
        target.write_text(converted, encoding="utf-8")
    theme = (_DOCS / "config.yml").read_text(encoding="utf-8")
    generated = f"docs_dir: pages\nsite_dir: docs-site\nnav: {json.dumps(navigation(pages))}\n"
    (build / "mkdocs.yml").write_text(theme + generated, encoding="utf-8")
    return pages, anchors


def _build_site(build: Path, pages: list[Page]) -> None:
    config = str(build / "mkdocs.yml")
    command = [sys.executable, "-m", "zensical", "build", "-f", config, "--clean", "--strict"]
    for _ in range(_ATTEMPTS):
        if subprocess.run(command, check=False).returncode:
            raise DocsError("zensical failed, see its messages above")
        missing = checks.unfinished(build / "pages", build / "docs-site", pages)
        if not missing:
            return
        print(f"Empty or incomplete pages: {', '.join(missing)}", flush=True)
    raise DocsError(f"empty or incomplete pages after {_ATTEMPTS} builds: {', '.join(missing)}")


def _build() -> None:
    _BUILD.mkdir(exist_ok=True)
    wiki = _wiki(_BUILD)
    pages, anchors = prepare(wiki, _BUILD)
    by_name = {page.name: page for page in pages}
    for name in ("CLI", "flow-comment"):
        if name not in by_name:
            raise DocsError(f"_Sidebar.md must list {name}.md: its tables are checked")
    checks.check_command_options((wiki / "CLI.md").read_text(encoding="utf-8"))
    checks.check_action_inputs(
        (wiki / "flow-comment.md").read_text(encoding="utf-8"),
        (_ROOT / "actions" / "flow-comment" / "action.yml").read_text(encoding="utf-8"),
    )
    site = _BUILD / "docs-site"
    _build_site(_BUILD, pages)
    checks.check_anchors(anchors, _BUILD / "pages", site)
    config = (_DOCS / "config.yml").read_text(encoding="utf-8")
    site_url = re.search(r"^site_url: (\S+)$", config, re.M)[1]
    files = [_ROOT / "README.md", _ROOT / "CONTRIBUTING.md"]
    checks.check_site_links(files, site_url, site)
    print(f"Built {len(pages)} pages into {site}")


def main() -> int:
    """Builds and checks the site; returns 1 with the reason when it cannot."""
    try:
        _build()
    except DocsError as error:
        print(f"docs: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
