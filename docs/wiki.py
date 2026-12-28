"""The wiki pages of the site: what `_Sidebar.md` lists and how their links are converted."""

import posixpath
import re
from dataclasses import dataclass
from pathlib import Path

from . import DocsError

LOGO_URL = "https://raw.githubusercontent.com/Kings-Products/actions-atlas/main/docs/logo.svg"

_ABOUT = re.compile(r"^\*\*\[\[(?:[^\]|]+\|)?Home\]\]\*\*$")
_SECTION = re.compile(r"^\*\*([^\[\]*]+)\*\*$")
_ITEM = re.compile(r"^- \[\[([^\]|]+)(?:\|([^\]]+))?\]\]$")
# Code is matched first, so that what looks like a link inside it is left alone.
_TOKEN = re.compile(
    r"(?P<code>^ *(?P<fence>`{3,})[\s\S]*?^ *(?P=fence) *$|`[^`\n]*`)"
    r"|\[\[(?P<title>[^\]|\n]+)(?:\|(?P<page>[^\]\n]+))?\]\]"
    r"|\]\((?P<address>[^)\s]+)(?P<extra>[^)\n]*)\)",
    re.M,
)


# A mark followed by a lower case word belongs to an abbreviation, as does the dot of "e.g." and
# "i.e." before anything.
_SENTENCE_END = re.compile(r"[.!?](?<!\b[Ee]\.g\.)(?<!\b[Ii]\.e\.)(?= [^a-z]|$)")


@dataclass(frozen=True)
class Page:
    """A wiki page listed in the sidebar.

    Attributes:
        name: File name in the wiki, without `.md`.
        title: Name in the site navigation.
        section: Section of the sidebar, empty for the pages above the first one.
        path: Markdown file of the page in the site sources.
    """

    name: str
    title: str
    section: str
    path: str


@dataclass(frozen=True)
class Anchor:
    """A link of a page to a heading of a page."""

    source: Page
    target: Page
    anchor: str


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def _path(name: str, section: str, first: bool) -> str:
    if not section:
        return "index.md" if first else f"{_slug(name)}.md"
    folder = _slug(section)
    return f"{folder}/{'index' if _slug(name) == folder else _slug(name)}.md"


def read_sidebar(wiki: Path) -> list[Page]:
    """Reads the pages of the site from `_Sidebar.md`, in its order.

    The first page above the first section is the landing page of the site. In a section, the page
    named like the section is the index of its folder.

    Args:
        wiki: Folder of the wiki.

    Returns:
        The listed pages.

    Raises:
        DocsError: If the sidebar is missing or has a line that cannot be read, or a listed page
            does not exist.
    """
    sidebar = wiki / "_Sidebar.md"
    if not sidebar.is_file():
        raise DocsError(f"the wiki has no _Sidebar.md: {wiki}")
    found: list[Page] = []
    section = ""
    for number, raw in enumerate(sidebar.read_text(encoding="utf-8").splitlines(), 1):
        line = raw.strip()
        if not line or _ABOUT.match(line):
            continue
        if heading := _SECTION.match(line):
            if not found:
                raise DocsError("_Sidebar.md must list the landing page before the first section")
            section = heading[1].strip()
            continue
        item = _ITEM.match(line)
        name = (item[2] or item[1]).strip().replace(" ", "-") if item else ""
        if not item or name == "Home":
            raise DocsError(f"_Sidebar.md line {number} cannot be read: {line!r}")
        if not (wiki / f"{name}.md").is_file():
            raise DocsError(f"_Sidebar.md lists {name}.md, which is not in the wiki")
        page = Page(name, item[1].strip(), section, _path(name, section, not found))
        if any(other.path == page.path for other in found):
            raise DocsError(f"_Sidebar.md gives two pages the address of {name}.md")
        found.append(page)
    if not found:
        raise DocsError("_Sidebar.md lists no page")
    return found


def navigation(pages: list[Page]) -> list[dict]:
    """The `nav` of the site: the pages above the first section, then one entry per section."""
    entries: list[dict] = []
    sections: dict[str, list] = {}
    for page in pages:
        if not page.section:
            entries.append({page.title: page.path})
            continue
        if page.section not in sections:
            sections[page.section] = []
            entries.append({page.section: sections[page.section]})
        sections[page.section].append({page.title: page.path})
    return entries


def describe(markdown: str, page: Page) -> str:
    """The first sentence of the paragraph under the title of a page, without its links.

    Raises:
        DocsError: If the page has no paragraph under its title.
    """
    lead = re.sub(r"\A# .*", "", markdown).strip().split("\n\n", 1)[0]
    if not lead or re.match(r"#|\||```|~~~|>|!|<|[-*+] |\d+\. ", lead):
        raise DocsError(f"{page.name}.md has no paragraph under its title, to describe it")
    text = " ".join(re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", lead).split())
    end = _SENTENCE_END.search(text)
    return text[: end.end()] if end else text


def llms_sections(pages: list[Page], descriptions: list[str]) -> dict[str, list]:
    """The `sections` of `llms.txt`: those of the sidebar, the pages above them under "Docs"."""
    sections: dict[str, list] = {}
    for page, description in zip(pages, descriptions, strict=True):
        sections.setdefault(page.section or "Docs", []).append({page.path: description})
    return sections


def convert(text: str, page: Page, pages: list[Page]) -> tuple[str, list[Anchor]]:
    """Turns the wiki links of a page into links between the files of the site.

    Args:
        text: Markdown of the wiki page.
        page: The page the text belongs to.
        pages: Every page of the site.

    Returns:
        The converted Markdown and the links to headings it holds.

    Raises:
        DocsError: If a link points to something that is not a page of the sidebar, or has a title.
    """
    known = {listed.name: listed for listed in pages}
    anchors: list[Anchor] = []
    folder = posixpath.dirname(page.path) or "."

    def address_of(link: str) -> str:
        if link == LOGO_URL:
            return f"{posixpath.relpath('logo.svg', folder)}){{ .atlas-logo }}"
        if re.match(r"[a-z][a-z+.-]*:", link):
            return f"{link})"
        name, mark, anchor = link.partition("#")
        target = known.get(name) if name else page
        if target is None:
            raise DocsError(f"{page.name}.md links to {link!r}, which is not a page of the sidebar")
        if anchor:
            anchors.append(Anchor(page, target, anchor))
        relative = posixpath.relpath(target.path, folder) if name else ""
        return f"{relative}{mark}{anchor})"

    def replace(match: re.Match) -> str:
        if match["code"]:
            return match[0]
        if match["extra"]:
            raise DocsError(f"{page.name}.md has a link with more than its address: {match[0][1:]}")
        if match["address"]:
            return f"]({address_of(match['address'])}"
        name = (match["page"] or match["title"]).strip().replace(" ", "-")
        return f"[{match['title']}]({address_of(name)}"

    return _TOKEN.sub(replace, text), anchors
