"""Helpers shared by the renderer tests: building sites, reading pages, checking links."""

import tempfile
from collections.abc import Iterator
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote, urlsplit

from actions_atlas.model import Model
from actions_atlas.render import SiteOptions, build_site
from actions_atlas.render._context import SiteContext
from actions_atlas.render._links import PageLinks
from helpers import RepoCase

_VOID = {"br", "hr", "img", "input", "link", "meta", "path", "circle", "rect", "use"}


class Element:
    """A parsed tag with its attributes and the text it contains."""

    def __init__(self, tag: str, attrs: dict[str, str | None]) -> None:
        self.tag = tag
        self.attrs = attrs
        self.text = ""

    @property
    def classes(self) -> set[str]:
        """The class names of the element."""
        return set((self.attrs.get("class") or "").split())


class Page(HTMLParser):
    """A generated HTML page, parsed for structure assertions."""

    def __init__(self, text: str) -> None:
        super().__init__()
        self.elements: list[Element] = []
        self._open: list[Element] = []
        self._ignore = 0
        self.visible_text: list[str] = []
        self.feed(text)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        element = Element(tag, dict(attrs))
        self.elements.append(element)
        if tag in ("script", "style"):
            self._ignore += 1
        if tag not in _VOID:
            self._open.append(element)

    def handle_endtag(self, tag: str) -> None:
        if tag in ("script", "style"):
            self._ignore -= 1
        if tag in _VOID:  # `<use/>` also arrives here, and must not close its parents
            return
        while self._open:
            if self._open.pop().tag == tag:
                break

    def handle_data(self, data: str) -> None:
        if self._ignore:
            return
        self.visible_text.append(data)
        for element in self._open:
            element.text += data

    def find(self, tag: str | None = None, cls: str | None = None, **attrs: str) -> list[Element]:
        """Elements matching a tag, a class and attribute values (`data_x` matches `data-x`)."""
        wanted = {name.replace("_", "-"): value for name, value in attrs.items()}
        return [
            e
            for e in self.elements
            if (tag is None or e.tag == tag)
            and (cls is None or cls in e.classes)
            and all(e.attrs.get(name) == value for name, value in wanted.items())
        ]

    def section_titles(self) -> list[str]:
        """Titles of the `<section class="section">` blocks, in order."""
        return [" ".join(h.text.split()) for h in self.find("h2", cls="h2")]

    def hrefs(self) -> list[str]:
        """Every link, stylesheet and script target."""
        return [
            e.attrs.get("href") or e.attrs.get("src") or ""
            for e in self.elements
            if (e.tag in ("a", "link") and e.attrs.get("href"))
            or (e.tag == "script" and e.attrs.get("src"))
        ]

    def ids(self) -> set[str]:
        """Every id on the page."""
        return {e.attrs["id"] for e in self.elements if e.attrs.get("id")}

    def text(self) -> str:
        """The visible text, whitespace collapsed."""
        return " ".join(" ".join(self.visible_text).split())


_HTML_VOID = {
    "area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr",
}  # fmt: skip
_ID_REFERENCES = ("aria-controls", "aria-labelledby", "aria-describedby", "for")


class _Structure(HTMLParser):
    """Collects what a validator would flag: tags left open, badly nested, duplicate ids."""

    def __init__(self) -> None:
        super().__init__()
        self.problems: list[str] = []
        self._open: list[str] = []
        self._ids: set[str] = set()
        self._references: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self._record(attrs)
        if tag not in _HTML_VOID:
            self._open.append(tag)

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self._record(attrs)

    def handle_endtag(self, tag: str) -> None:
        if tag not in self._open:
            self.problems.append(f"</{tag}> closes nothing")
            return
        while (open_tag := self._open.pop()) != tag:
            self.problems.append(f"<{open_tag}> is not closed before </{tag}>")

    def _record(self, attrs: list[tuple[str, str | None]]) -> None:
        names = [name for name, _ in attrs]
        for name in {n for n in names if names.count(n) > 1}:
            self.problems.append(f"attribute {name} given twice")
        for name, value in attrs:
            if name == "id" and value is not None:
                if value in self._ids:
                    self.problems.append(f"duplicate id {value!r}")
                self._ids.add(value)
            elif name in _ID_REFERENCES and value:
                self._references.extend(value.split())

    def finish(self) -> list[str]:
        self.close()
        self.problems += [f"<{tag}> is never closed" for tag in self._open]
        self.problems += [
            f"reference to missing id {ref!r}" for ref in self._references if ref not in self._ids
        ]
        return self.problems


def html_problems(text: str) -> list[str]:
    """Structural problems of an HTML document: unclosed or badly nested tags, id mistakes.

    Returns:
        One line per problem; empty when the document is well formed.
    """
    parser = _Structure()
    parser.feed(text)
    return parser.finish()


def read_page(site: Path, path: str) -> Page:
    """Parse one page of a built site."""
    return Page((site / path).read_text(encoding="utf-8"))


def broken_links(site: Path) -> list[str]:
    """Internal links of a built site that point to a missing file or a missing anchor.

    Args:
        site: Folder of the site.

    Returns:
        One line per broken link, `page -> target`; empty when every link resolves.
    """
    pages: dict[Path, Page] = {}

    def page_at(path: Path) -> Page:
        if path not in pages:
            pages[path] = Page(path.read_text(encoding="utf-8"))
        return pages[path]

    problems = []
    for html in sorted(site.rglob("*.html")):
        for target in page_at(html).hrefs():
            problem = _check(site, html, target, page_at)
            if problem:
                problems.append(f"{html.relative_to(site)} -> {target}: {problem}")
    return problems


def _check(site: Path, source: Path, target: str, page_at) -> str | None:
    parts = urlsplit(target)
    if parts.scheme or parts.netloc:
        return None
    destination = (
        (source.parent / unquote(parts.path)).resolve() if parts.path else source.resolve()
    )
    if not destination.is_relative_to(site.resolve()) or not destination.is_file():
        return "missing file"
    anchored = parts.fragment and destination.suffix == ".html"
    if anchored and unquote(parts.fragment) not in page_at(destination).ids():
        return "missing anchor"
    return None


class SiteCase(RepoCase):
    """A test case that builds a site from throwaway repository files."""

    def build(
        self, files: dict[str, str], repository: str | None = "acme/tools", **options
    ) -> Path:
        """Read the files as a repository and build its site into a temp folder."""
        model = self.read(files, repository=repository)
        return self.build_model(model, **options)

    def build_model(self, model: Model, **options) -> Path:
        """Build the site of a model; `options` are the `SiteOptions` fields."""
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        site = Path(tmp.name)
        build_site(model, site, SiteOptions(**options), self.root.name)
        return site

    def context(
        self, files: dict[str, str], repository: str | None = "acme/tools", **options
    ) -> SiteContext:
        """Read the files as a repository and prepare the shared state of its page builders."""
        model = self.read(files, repository=repository)
        return SiteContext.create(model, SiteOptions(**options), self.root.name)

    def links(self, ctx: SiteContext, here: str = "index.html") -> PageLinks:
        """Link builder of the page at `here`."""
        return ctx.links(here)

    def tree(self, site: Path) -> dict[str, bytes]:
        """Every file of the site with its bytes."""
        return {
            str(p.relative_to(site)): p.read_bytes() for p in sorted(site.rglob("*")) if p.is_file()
        }


def iter_html(site: Path) -> Iterator[Path]:
    """Every HTML file of a site."""
    yield from sorted(site.rglob("*.html"))


FULL_FILES = {
    "action.yml": """
        name: root
        description: The root action
        runs: {using: composite, steps: [{run: echo hi, shell: bash}]}
        """,
    "actions/build/action.yml": """
        name: build
        description: Builds. Use `git/tag` after it.
        inputs:
          target: {description: Where to build, required: true}
          mode: {description: Build mode, default: fast}
        outputs:
          path: {description: Built file, value: "${{ steps.b.outputs.path }}"}
        runs:
          using: composite
          steps:
            - name: Compile
              id: b
              uses: actions/checkout@v4
            - run: make
              shell: bash
              if: always()
        """,
    "actions/git/tag/action.yml": """
        name: tag
        description: Creates a tag
        runs: {using: composite, steps: [{uses: ./actions/build, with: {target: x}}]}
        """,
    "actions/git/untag/action.yml": """
        name: untag
        description: Deprecated, use git/tag instead
        runs: {using: composite, steps: [{run: echo}]}
        """,
    "actions/image/action.yml": """
        name: image
        description: Runs in a container
        runs: {using: docker, image: Dockerfile, args: [one, two]}
        """,
    "actions/node/action.yml": """
        name: node
        runs: {using: node20, main: dist/index.js, post: dist/post.js}
        """,
    ".github/workflows/ci.yml": """
        name: ci
        # Checks the repository.
        on:
          workflow_call:
            inputs:
              flag: {description: A flag, type: boolean, default: false}
              name: {description: A name, type: string, required: true}
            secrets:
              token: {description: A token, required: true}
            outputs:
              result: {description: The result, value: "${{ jobs.test.outputs.result }}"}
        permissions: {contents: read}
        jobs:
          build:
            runs-on: ubuntu-latest
            steps:
              - uses: ./actions/build
                with: {target: x}
              - uses: actions/upload-artifact@v4
                with: {name: dist, path: out}
          test:
            runs-on: windows-latest
            needs: [build]
            if: github.event_name == 'push'
            outputs: {result: "${{ steps.t.outputs.result }}"}
            steps:
              - uses: actions/download-artifact@v4
                with: {name: dist}
              - id: t
                run: echo "result=1" >> $GITHUB_OUTPUT
          call:
            needs: test
            uses: ./.github/workflows/leaf.yml
        """,
    ".github/workflows/leaf.yml": """
        name: leaf
        on: {workflow_call: {}}
        jobs:
          one:
            runs-on: macos-latest
            steps: [{run: echo}]
        """,
    ".github/workflows/push.yml": """
        name: push
        on: [push, pull_request]
        jobs:
          call:
            uses: ./.github/workflows/ci.yml
            with: {name: x}
            secrets: inherit
        """,
}
