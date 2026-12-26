"""Checks of the built site: its pages, its links and what its tables say about the code."""

import argparse
import re
from pathlib import Path
from urllib.parse import urljoin

from actions_atlas.cli import build_parser

from . import DocsError
from .wiki import Anchor, Page

_FENCE = re.compile(r"^( *)(`{3,}).*?^\1\2 *$", re.M | re.S)


def prose(text: str) -> str:
    """Markdown without its fenced code blocks."""
    return _FENCE.sub("", text)


def built_file(site: Path, path: str) -> Path:
    """The HTML file the site builds from the Markdown file at `path`."""
    source = Path(path)
    folder = source.parent if source.stem == "index" else source.with_suffix("")
    return site / folder / "index.html"


def _read(file: Path) -> str:
    return file.read_text(encoding="utf-8") if file.is_file() else ""


def _words(text: str) -> set[str]:
    return set(re.findall(r"[A-Za-z]{4,}", text))


def is_complete(markdown: str, html: str) -> bool:
    """Whether a built page is whole: its end, every heading and every word of its source."""
    body = prose(markdown)
    # An image's text and an admonition's type are not in the built page's text.
    text = re.sub(r"!\[[^\]]*\]\([^)]*\)|^ *(?:!!!|\?\?\?\+?) *\w+", " ", body, flags=re.M)
    text = re.sub(r"\]\([^)]*\)|\{[^}]*\}|<[^>]*>", " ", text)
    article = re.search(r"<article.*?</article>", html, re.S)
    shown = _words(re.sub(r"<[^>]*>", " ", article[0])) if article else set()
    return (
        html.rstrip().endswith("</html>")
        and "<h1" in html
        and len(re.findall(r"<h[2-6] id=", html)) >= len(re.findall(r"^##+ ", body, re.M))
        and _words(text) <= shown
    )


def unfinished(sources: Path, site: Path, pages: list[Page]) -> list[str]:
    """Names of the pages that the site does not hold, or holds empty or in part."""
    return [
        page.name
        for page in pages
        if not is_complete(_read(sources / page.path), _read(built_file(site, page.path)))
    ]


def _github_anchors(markdown: str) -> set[str]:
    titles = re.findall(r"^#{1,6} +(.+)$", prose(markdown), re.M)
    return {re.sub(r"[^\w\s-]", "", title).strip().lower().replace(" ", "-") for title in titles}


def check_anchors(anchors: list[Anchor], sources: Path, site: Path) -> None:
    """Checks that every linked heading has the same anchor on the site and in the wiki.

    Raises:
        DocsError: If a link points to an anchor that one of the two does not have.
    """
    broken = [
        f"{link.source.name}.md -> {link.target.name}#{link.anchor}"
        for link in anchors
        if f'id="{link.anchor}"' not in _read(built_file(site, link.target.path))
        or link.anchor not in _github_anchors(_read(sources / link.target.path))
    ]
    if broken:
        raise DocsError(f"broken anchors: {', '.join(broken)}")


def _reaches(site: Path, path: str, anchor: str | None) -> bool:
    """Whether `path` of the site is a page or a file that it has, with the heading `anchor`."""
    target = site / path
    if not target.is_file():
        target /= "index.html"
    return target.is_file() and (not anchor or f'id="{anchor}"' in _read(target))


def check_site_links(files: list[Path], site_url: str, site: Path) -> None:
    """Checks that every link of the repository's files to the site reaches a page and a heading.

    Raises:
        DocsError: If a link points to a page or an anchor the built site does not have.
    """
    link = re.compile(re.escape(site_url) + r"([^)\s#]*)(?:#([^)\s]+))?")
    broken = []
    for file in files:
        for match in link.finditer(prose(file.read_text(encoding="utf-8"))):
            if not _reaches(site, match[1], match[2]):
                broken.append(f"{file.name}: {match[0]}")
    if broken:
        raise DocsError(f"links to the site that lead nowhere: {', '.join(broken)}")


def check_text_copies(site: Path, site_url: str, pages: list[Page]) -> None:
    """Checks that the Markdown copies, `llms.txt` and `llms-full.txt` hold every page.

    Raises:
        DocsError: If a page is missing from one of them.
    """
    index, full = _read(site / "llms.txt"), _read(site / "llms-full.txt")
    broken = []
    for page in pages:
        file = built_file(site, page.path).with_suffix(".md")
        copy, path = _read(file).strip(), file.relative_to(site).as_posix()
        if not copy:
            broken.append(f"{path} is missing")
        if f"(<{site_url}{path}>)" not in index:
            broken.append(f"llms.txt misses {page.name}")
        if not copy or copy not in full:
            broken.append(f"llms-full.txt misses {page.name}")
    if broken:
        raise DocsError(f"pages missing from the text files: {', '.join(broken)}")


def check_text_pointers(site: Path, site_url: str, pages: list[Page]) -> None:
    """Checks that every page tells an AI where its text is, under the title and in its head.

    Raises:
        DocsError: If a page lacks the line or one of the two links, or one points elsewhere.
    """
    broken = []
    for page in pages:
        file = built_file(site, page.path)
        copy = file.with_suffix(".md").relative_to(site).as_posix()
        address = site_url + copy.removesuffix("index.md")
        html = _read(file)
        head, _, body = html.partition("</head>")
        line = re.search(r'</h1><p class="atlas-ai">(.*?)</p>', body, re.S)
        found = {
            "line under the title": re.findall(r'href="([^"]*)"', line[1]) if line else [],
            "describedby link": re.findall(r'<link rel="describedby" href="([^"]*)">', head),
            "alternate link": re.findall(
                r'<link rel="alternate" type="text/markdown" href="([^"]*)">', head
            ),
        }
        expected = {
            "line under the title": [site_url + copy, site_url + "llms-full.txt"],
            "describedby link": [site_url + "llms.txt"],
            "alternate link": [site_url + copy],
        }
        broken += [
            f"{page.name}: {what}"
            for what, links in found.items()
            if [urljoin(address, link) for link in links] != expected[what]
        ]
    if broken:
        raise DocsError(f"pages without their pointers to the text: {', '.join(broken)}")


def _section(markdown: str, heading: str, page: str) -> str:
    parts = markdown.split(f"\n## {heading}\n", 1)
    if len(parts) == 1:
        raise DocsError(f"{page}.md has no '## {heading}' section")
    return parts[1].split("\n## ", 1)[0]


def _first_column(markdown: str, header: str, page: str) -> list[str]:
    """The first cell of every row of the table whose first header cell is `header`."""
    table = re.search(rf"^\| {header} \|.*\n\|[-| ]+\n((?:\|.*\n?)+)", markdown, re.M)
    if not table:
        raise DocsError(f"{page}.md has no table of '{header}'")
    return [row.split("|")[1].strip() for row in table[1].splitlines()]


def check_command_options(markdown: str) -> None:
    """Checks that the command line page lists exactly the options of every command.

    Args:
        markdown: Text of the `CLI` wiki page.

    Raises:
        DocsError: If a command has no option table or the table differs from the parser.
    """
    commands = next(
        action.choices
        for action in build_parser()._actions
        if isinstance(action, argparse._SubParsersAction)
    )
    for name, parser in commands.items():
        options = {option for action in parser._actions for option in action.option_strings}
        options -= {"-h", "--help"}
        cells = _first_column(_section(markdown, name, "CLI"), "Option", "CLI")
        listed = {option for cell in cells for option in re.findall(r"`(-[\w-]+)`", cell)}
        if listed != options:
            differing = ", ".join(sorted(listed ^ options))
            raise DocsError(f"CLI.md and the parser differ on the options of {name}: {differing}")


def check_action_inputs(markdown: str, action: str) -> None:
    """Checks that the `flow-comment` page lists the inputs of the action, in order.

    Args:
        markdown: Text of the `flow-comment` wiki page.
        action: Text of the action's `action.yml`.

    Raises:
        DocsError: If the table differs from the inputs of the action.
    """
    declared = action.split("\ninputs:\n", 1)[1].split("\nruns:\n", 1)[0]
    inputs = re.findall(r"^  ([\w-]+):$", declared, re.M)
    cells = _first_column(_section(markdown, "Inputs", "flow-comment"), "Input", "flow-comment")
    listed = [cell.strip("`") for cell in cells]
    if listed != inputs:
        raise DocsError(f"flow-comment.md lists the inputs {listed}, action.yml has {inputs}")
