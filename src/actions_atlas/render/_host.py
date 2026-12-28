"""A built page of an existing site, used as the template of every page.

The page is changed only where it has to be: its markers, the relative URLs, the title and the
metadata, its style sheets (moved into a cascade layer) and the links of the reference. Every
other byte stays as the site's own generator wrote it.
"""

from __future__ import annotations

import posixpath
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from functools import partial
from html import escape, unescape
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import quote, unquote, urljoin, urlsplit

from ._links import INDEX_PATH
from ._menu import MenuClasses
from ._options import OptionsError

CONTENT_MARKER = "actions-atlas:content"
MENU_MARKER = "actions-atlas:menu"
_LAYER = "actions-atlas-host"
_VOID = frozenset(
    "area base br col embed hr img input link meta param source track wbr".split()  # noqa: SIM905
)
_URL_ATTRIBUTES = frozenset(
    {"href", "src", "action", "formaction", "poster", "xlink:href", "data-src",
     "data-content_root", "data-url_root"}
)  # fmt: skip
_SRCSET_ATTRIBUTES = frozenset({"srcset", "imagesrcset", "data-srcset"})
_IMAGE_METADATA = frozenset({"og:image", "twitter:image"})
_ATTRIBUTE = re.compile(r"""([^\s/>"'=]+)(?:(\s*=\s*)("[^"]*"|'[^']*'|[^\s>]+))?""")
_CSS_GUARDS = re.compile(r"\A\s*<!--|-->\s*\Z")
# A quoted address may hold spaces; `@import url(...)` is left to the `url(` branch.
_CSS_URL = re.compile(
    r"""(url\(\s*|@import\s+(?!url\())(?:(["'])((?:\\.|(?!\2)[^\\\n])*)\2|([^"')\s;]+))""", re.I
)
_UNLAYERABLE_AT_RULE = re.compile(r"@(?:import|namespace)\b", re.I)
_REFRESH = re.compile(r"""(;\s*url\s*=\s*["']?)([^"']+)""", re.I)
_SRCSET_ITEM = re.compile(r"([\s,]*)(\S*[^\s,])([^,]*)")
# Where generators tell their scripts the way to the site root: the JSON settings of Material and
# Zensical, and inline scripts of theirs and of MkDocs.
_CONFIG_ID = "__config"
_CONFIG_URLS = (re.compile(r"""("(?:base|search)"\s*:\s*")([^"]*)(")"""),)
_SCRIPT_URLS = (
    re.compile(r"""(new URL\(")([^"]*)(",\s*location\))"""),
    re.compile(r"""(\bbase_url\s*=\s*["'])([^"']*)(["'])"""),
)
_TITLE_SEPARATOR = re.compile(r"\s+(?:—|\u2013|-|\||·)\s+")
_PERMALINK = re.compile(r"<a\b[^>]*headerlink[^>]*>.*?</a>", re.S)
_TOGGLE_ATTRIBUTES = frozenset({"data-toggle", "data-bs-toggle", "aria-haspopup"})
_TOGGLE_CLASSES = frozenset({"dropdown", "dropdown-toggle"})
_CURRENT_MARK = re.compile(r"current|active", re.IGNORECASE)


@dataclass(eq=False)
class _Element:
    """A tag of the page: where its start tag is and where its content ends."""

    tag: str
    attrs: dict[str, str]
    start: int
    body: int
    parent: _Element | None
    close: int | None = None
    children: list[_Element] = field(default_factory=list)

    @property
    def classes(self) -> tuple[str, ...]:
        return tuple(self.attrs.get("class", "").split())

    def ancestors(self) -> list[_Element]:
        found, node = [], self.parent
        while node:
            found.append(node)
            node = node.parent
        return found

    def descendants(self) -> list[_Element]:
        found = []
        for child in self.children:
            found += [child, *child.descendants()]
        return found


class _Reader(HTMLParser):
    """Records every element with its offsets in the text, and the marker comments."""

    def __init__(self, text: str) -> None:
        super().__init__()
        self._lines = [0, *(found.end() for found in re.finditer("\n", text))]
        self.elements: list[_Element] = []
        self.content_markers: list[tuple[int, int]] = []
        self.menu_markers: list[tuple[int, int]] = []
        self._open: list[_Element] = []
        self.feed(text)
        self.close()

    def _offset(self) -> int:
        line, column = self.getpos()
        return self._lines[line - 1] + column

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        start = self._offset()
        if tag == "li":
            self._close_omitted_item(start)
        element = _Element(
            tag,
            {name: value or "" for name, value in attrs},
            start,
            start + len(self.get_starttag_text()),
            self._open[-1] if self._open else None,
        )
        if element.parent:
            element.parent.children.append(element)
        self.elements.append(element)
        if tag not in _VOID:
            self._open.append(element)

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.handle_starttag(tag, attrs)
        if tag not in _VOID:
            self._open.pop().close = self.elements[-1].body

    def handle_endtag(self, tag: str) -> None:
        if not any(element.tag == tag for element in self._open):
            return
        position = self._offset()
        while self._open:
            element = self._open.pop()
            element.close = position
            if element.tag == tag:
                break

    def handle_comment(self, data: str) -> None:
        start = self._offset()
        span = (start, start + len(data) + len("<!---->"))
        if data.strip() == CONTENT_MARKER:
            self.content_markers.append(span)
        elif data.strip() == MENU_MARKER:
            self.menu_markers.append(span)

    def _close_omitted_item(self, position: int) -> None:
        """End the open list item of the same list: HTML lets `</li>` be left out."""
        for index in range(len(self._open) - 1, -1, -1):
            if self._open[index].tag in ("ul", "ol", "menu"):
                return
            if self._open[index].tag == "li":
                for element in self._open[index:]:
                    element.close = position
                del self._open[index:]
                return


@dataclass(frozen=True)
class MenuPlace:
    """Where the groups go in a host menu that has no marker."""

    start: int
    link: _Element
    classes: MenuClasses


@dataclass(frozen=True)
class PageContent:
    """What one page puts into the host page.

    Attributes:
        path: Path of the page inside the output folder.
        content: Markup that replaces the content marker.
        title: Name of the page for the browser tab; None keeps the host's title.
        description: Text of the description metadata; None keeps the host's.
        head: Markup added at the end of `head`.
    """

    path: str
    content: str
    title: str | None
    description: str | None
    head: str


class HostPage:
    """The host page, read once before anything is written."""

    def __init__(self, path: Path, text: str) -> None:
        self.path = path
        self._text = text
        self._reader = _Reader(text)

    @classmethod
    def read(cls, path: Path) -> HostPage:
        """Read and check a host page.

        Raises:
            OptionsError: The page is missing or not UTF-8, sets `<base href>`, or does not hold
                the content marker exactly once.
        """
        if not path.is_file():
            raise OptionsError(f"host page {path} was not found; build your site first")
        try:
            text = path.read_bytes().decode("utf-8")
        except UnicodeDecodeError as error:
            raise OptionsError(f"host page {path} is not UTF-8: {error}") from error
        page = cls(path.resolve(), text)
        found = len(page._reader.content_markers)
        if found == 0:
            raise OptionsError(
                f"host page {path} has no <!-- {CONTENT_MARKER} --> comment. If actions-atlas "
                "wrote this page, build your site again first; if your generator strips "
                "comments, turn its HTML minification off"
            )
        if found > 1:
            raise OptionsError(f"host page {path} has <!-- {CONTENT_MARKER} --> {found} times")
        if any(e.tag == "base" and e.attrs.get("href") for e in page._reader.elements):
            raise OptionsError(f"host page {path} sets <base href>, which would break the links")
        return page

    @property
    def has_menu_marker(self) -> bool:
        """Whether the page says where the menu goes."""
        return bool(self._reader.menu_markers)

    def unlayerable(self) -> str | None:
        """The first style sheet of the page that cannot go into a cascade layer, or None.

        A sheet left outside a layer beats every layered one, so one such sheet means that none
        is layered: the page's own look must not change.
        """
        for element in self._reader.elements:
            if _is_sheet(element) and not _can_be_layered(element):
                return element.attrs["href"]
            if _is_css(element) and _UNLAYERABLE_AT_RULE.search(self._inner(element)):
                return "a <style> element with @import"
        return None

    def check_output(self, output: Path) -> None:
        """Refuse an output folder that cannot be part of the same site as the host page.

        The files the page loads by relative URL show how far up its site goes.

        Raises:
            OptionsError: `output` is outside the folder that holds the page and those files.
        """
        if output.resolve().drive != self.path.drive:
            raise OptionsError(f"output {output} is on another drive than the host page")
        folder = self.path.parent.as_posix()
        loaded = [
            url
            for element in self._reader.elements
            for name in ("href", "src")
            if (element.tag == "link" and name == "href" and "stylesheet" in _rel(element))
            or (element.tag in ("script", "img") and name == "src")
            if (url := element.attrs.get(name, "")) and _is_relative(url)
        ]
        if not loaded:
            return
        targets = [posixpath.normpath(posixpath.join(folder, urlsplit(u).path)) for u in loaded]
        root = Path(posixpath.commonpath([folder, *map(posixpath.dirname, targets)]))
        if not output.resolve().is_relative_to(root):
            raise OptionsError(
                f"output {output} is outside {root}, the folder of the site of the host page: "
                "its links could not reach the site's files"
            )

    def menu_place(self) -> MenuPlace | None:
        """The list item of the host's menu that links to the host page, or None.

        A link with the page's address wins over `#`. Then the one in the largest menu wins: a
        sidebar over a row of tabs.
        """
        candidates = []
        for element in self._reader.elements:
            if element.tag != "a" or "href" not in element.attrs:
                continue
            ancestors = element.ancestors()
            item = next((e for e in ancestors if e.tag == "li"), None)
            if item is None or item.close is None or not self._links_here(element, item):
                continue
            lists = [e for e in ancestors if e.tag in ("ul", "ol")]
            if lists and not _is_toggle(element):
                size = sum(e.tag == "li" for e in lists[-1].descendants())
                exact = element.attrs["href"].strip() != "#"
                candidates.append(((exact, size), element, item))
        if not candidates:
            return None
        _, link, item = max(candidates, key=lambda candidate: candidate[0])
        return MenuPlace(item.close, link, _copied_classes(link, item))

    def render(
        self,
        page: PageContent,
        output: Path,
        menu: str | None = None,
        place: MenuPlace | None = None,
    ) -> str:
        """The host page with one page of the reference in it.

        Args:
            page: What goes in.
            output: The output folder.
            menu: Markup of the menu, when the host page has a place for it.
            place: The place in the host's menu, used when there is no menu marker.
        """
        folder = quote(self.path.parent.as_posix())
        here = posixpath.dirname(
            posixpath.join(quote(output.resolve().as_posix()), quote(page.path))
        )
        move = self._mover(folder, here, output)
        edits: list[tuple[int, int, str]] = [
            (*self._reader.content_markers[0], page.content),
        ]
        if menu is not None:
            if self.has_menu_marker:
                edits += [(*span, menu) for span in self._reader.menu_markers]
            elif place:
                edits.append((place.start, place.start, menu))
        catalog_link = quote(posixpath.relpath(INDEX_PATH, posixpath.dirname(page.path) or "."))
        layered = self.unlayerable() is None
        for element in self._reader.elements:
            start_tag = self._start_tag(element, page, output, move, layered)
            if place and element is place.link and element.attrs["href"] in ("#", ""):
                start_tag = _set_attribute(start_tag, "href", lambda _: catalog_link)
            if start_tag != self._raw(element):
                edits.append((element.start, element.body, start_tag))
            edits += self._content_edits(element, page, move, layered)
        edits += self._head_edits(page)
        text, position = [], 0
        for start, end, replacement in sorted(edits, key=lambda edit: edit[:2]):
            text += [self._text[position:start], replacement]
            position = end
        return "".join([*text, self._text[position:]])

    def _raw(self, element: _Element) -> str:
        return self._text[element.start : element.body]

    def _inner(self, element: _Element) -> str:
        return "" if element.close is None else self._text[element.body : element.close]

    def _heading(self) -> str:
        """The text of the first `h1` of the page, without its permalink."""
        heading = next((e for e in self._reader.elements if e.tag == "h1"), None)
        inner = _PERMALINK.sub("", self._inner(heading)) if heading else ""
        return " ".join(unescape(re.sub(r"<[^>]*>", "", inner)).split())

    def _title(self, name: str, old: str) -> str:
        """The new text of `title`: the page's name, then the part that names the host's site."""
        old = " ".join(unescape(old).split())
        heading = self._heading()
        rest = old.removeprefix(heading) if heading and old.startswith(heading) else ""
        separator = _TITLE_SEPARATOR.match(rest)
        return escape(f"{name} — {rest[separator.end() :] if separator else old}", quote=False)

    def _links_here(self, link: _Element, item: _Element) -> bool:
        """Whether a link of a menu points to the host page itself."""
        url = link.attrs["href"].strip()
        if url == "#":
            return any(_CURRENT_MARK.search(c) for c in (*link.classes, *item.classes))
        if not _is_relative(url) or urlsplit(url).fragment:
            return False
        parts = urlsplit(url)
        target = posixpath.normpath(
            posixpath.join(self.path.parent.as_posix(), unquote(parts.path))
        )
        return self._is_host_page(target)

    def _is_host_page(self, target: str) -> bool:
        folder = self.path.parent.as_posix()
        return target == self.path.as_posix() or (
            self.path.name == "index.html" and target == folder
        )

    def _mover(self, folder: str, here: str, output: Path) -> Callable[..., str]:
        """A function that rewrites a URL of the host page for a page in the folder `here`.

        With `follow`, for the links a reader clicks, a link to the empty page itself leads to
        the catalog. Addresses that scripts build on keep naming the same folder.
        """
        overwritten = self.path == output.resolve() / INDEX_PATH

        def move(url: str, *, follow: bool = False) -> str:
            stripped = url.strip()
            if not _is_relative(stripped):
                return url
            parts = urlsplit(stripped)
            target = posixpath.normpath(posixpath.join(folder, parts.path))
            names_folder = parts.path.endswith("/") or posixpath.basename(parts.path) in (".", "..")
            if follow and not overwritten and self._is_host_page(unquote(target)):
                target = quote(output.resolve().as_posix())
                if not names_folder:
                    target = posixpath.join(target, INDEX_PATH)
            moved = posixpath.relpath(target, here)
            if names_folder:
                moved = "./" if moved == "." else f"{moved}/"
            if moved.rstrip("/") == parts.path.rstrip("/"):
                return url
            query = f"?{parts.query}" if parts.query else ""
            fragment = f"#{parts.fragment}" if parts.fragment else ""
            return f"{moved}{query}{fragment}"

        return move

    def _start_tag(
        self,
        element: _Element,
        page: PageContent,
        output: Path,
        move: Callable[..., str],
        layered: bool,
    ) -> str:
        """The start tag of an element as the page needs it; empty to drop the element."""
        raw, attrs = self._raw(element), element.attrs
        target = output.resolve() / page.path
        rel = _rel(element)
        if element.tag == "link":
            if "describedby" in rel or (
                "alternate" in rel and attrs.get("type") == "text/markdown"
            ):
                return ""
            if "canonical" in rel:
                return _set_attribute(raw, "href", lambda url: self._public_url(url, target))
            if layered and _is_sheet(element):
                return _layered(element, move(attrs["href"]))
        if element.tag == "meta":
            name = attrs.get("property") or attrs.get("name", "")
            value = {
                "description": page.description,
                "og:description": page.description,
                "og:title": page.title,
            }.get(name)
            if value is not None:
                return _set_attribute(raw, "content", lambda _: value)
            if name == "og:url":
                return _set_attribute(raw, "content", lambda url: self._public_url(url, target))
            if name in _IMAGE_METADATA:
                return _set_attribute(raw, "content", move)
            if attrs.get("http-equiv", "").lower() == "refresh":
                follow = lambda m: m[1] + move(m[2], follow=True)  # noqa: E731
                return _set_attribute(raw, "content", lambda value: _REFRESH.sub(follow, value))
            return raw
        for name in attrs:
            if name in _URL_ATTRIBUTES or (name == "data" and element.tag == "object"):
                follow = name == "href" and element.tag in ("a", "area")
                raw = _set_attribute(raw, name, partial(move, follow=follow))
            elif name in _SRCSET_ATTRIBUTES:
                raw = _set_attribute(raw, name, lambda value: _move_srcset(value, move))
            elif name == "style":
                raw = _set_attribute(raw, name, lambda value: _move_css(value, move))
        return raw

    def _content_edits(
        self, element: _Element, page: PageContent, move: Callable[..., str], layered: bool
    ) -> list[tuple[int, int, str]]:
        """Changes inside `title`, `style` and `script` elements."""
        if element.close is None or element.tag not in ("title", "style", "script"):
            return []
        old = self._inner(element)
        new = old
        if element.tag == "title":
            if page.title is not None and not any(e.tag == "svg" for e in element.ancestors()):
                new = self._title(page.title, old)
        elif element.tag == "style":
            new = _move_css(old, move)
            if layered and _is_css(element) and old.strip():
                # Old guards are ignored only at the top level of a sheet.
                new = f"@layer {_LAYER} {{{_CSS_GUARDS.sub('', new)}}}"
        else:
            config = element.attrs.get("id") == _CONFIG_ID
            for pattern in _CONFIG_URLS if config else _SCRIPT_URLS:
                new = pattern.sub(lambda m: m[1] + _move_base(m[2], move) + m[3], new)
        return [] if new == old else [(element.body, element.close, new)]

    def _head_edits(self, page: PageContent) -> list[tuple[int, int, str]]:
        elements = self._reader.elements
        head = next((e for e in elements if e.tag == "head" and e.close is not None), None)
        if head:
            position = head.close
        else:
            body = next((e for e in elements if e.tag == "body"), None)
            position = body.start if body else self._reader.content_markers[0][0]
        return [(position, position, page.head)]

    def _public_url(self, url: str, target: Path) -> str:
        """The public address of the page written at `target`, from the one of the host page."""
        if target == self.path:
            return url
        relative = quote(posixpath.relpath(target.as_posix(), self.path.parent.as_posix()))
        try:
            return urljoin(url, relative)
        except ValueError:
            return url


def _rel(element: _Element) -> list[str]:
    return element.attrs.get("rel", "").lower().split()


def _is_relative(url: str) -> bool:
    try:
        parts = urlsplit(url)
    except ValueError:
        return False
    return bool(parts.path) and not parts.scheme and not parts.netloc and parts.path[0] != "/"


def _is_sheet(element: _Element) -> bool:
    """Whether a link brings a style sheet in: now, or once a preload turns into one."""
    if element.tag != "link" or not element.attrs.get("href"):
        return False
    rel = _rel(element)
    preload = "preload" in rel and element.attrs.get("as") == "style" and "onload" in element.attrs
    return preload or ("stylesheet" in rel and "alternate" not in rel)


def _can_be_layered(element: _Element) -> bool:
    """Whether an `@import` can stand for this stylesheet link without losing anything."""
    kept = {"integrity", "onload", "disabled"}
    return "stylesheet" in _rel(element) and not kept & element.attrs.keys()


def _is_css(element: _Element) -> bool:
    return element.tag == "style" and element.attrs.get("type", "").lower() in ("", "text/css")


def _is_toggle(link: _Element) -> bool:
    """Whether a link opens a submenu and is no entry of its own."""
    return bool(_TOGGLE_ATTRIBUTES & link.attrs.keys() or _TOGGLE_CLASSES & set(link.classes))


def _layered(element: _Element, url: str) -> str:
    """A style element that loads a sheet of the host in a cascade layer below the reference."""
    attributes = "".join(
        f' {name}="{escape(value)}"'
        for name, value in element.attrs.items()
        if name in ("id", "media", "title", "nonce") or name.startswith("data-")
    )
    quoted = url.replace("\\", "\\\\").replace('"', '\\"').replace("<", "\\3c ")
    return f'<style{attributes}>@import url("{quoted}") layer({_LAYER});</style>'


def _set_attribute(tag: str, name: str, change: Callable[[str], str]) -> str:
    """Change one attribute value of a start tag, leaving the rest of its text as written."""
    start = re.match(r"<[^\s/>]+", tag).end()
    for found in _ATTRIBUTE.finditer(tag, start):
        if found[1].lower() != name or found[3] is None:
            continue
        quoted = found[3]
        old = unescape(quoted[1:-1] if quoted[0] in "\"'" else quoted)
        new = change(old)
        if new == old:
            return tag
        return f'{tag[: found.start(3)]}"{escape(new)}"{tag[found.end(3) :]}'
    return tag


def _move_srcset(value: str, move: Callable[[str], str]) -> str:
    return _SRCSET_ITEM.sub(lambda m: m[1] + move(m[2]) + m[3], value)


def _move_css(css: str, move: Callable[[str], str]) -> str:
    def moved(found: re.Match[str]) -> str:
        opening, quoted = found[1], found[2] or ""
        return f"{opening}{quoted}{move(found[3] if quoted else found[4])}{quoted}"

    return _CSS_URL.sub(moved, css)


def _move_base(url: str, move: Callable[[str], str]) -> str:
    """A way to a folder of the site, which is written without the final slash."""
    if not _is_relative(url):
        return url
    moved = move(f"{url.rstrip('/') or '.'}/")
    return moved if url.endswith("/") else moved.rstrip("/") or "."


def _copied_classes(link: _Element, item: _Element) -> MenuClasses:
    """The classes to give the new entries, taken from the neighbours of the host's own link."""
    parent = item.parent
    siblings = [c for c in parent.children if c.tag == "li" and c is not item] if parent else []
    sibling, sibling_link = item, link
    for candidate in siblings:
        inner = next((e for e in candidate.descendants() if e.tag == "a"), None)
        if inner:
            sibling, sibling_link = candidate, inner
            break

    def plain(element: _Element) -> tuple[str, ...]:
        return tuple(c for c in element.classes if not _CURRENT_MARK.search(c))

    def marks(element: _Element) -> tuple[str, ...]:
        return tuple(c for c in element.classes if _CURRENT_MARK.search(c))

    return MenuClasses(
        plain(parent) if parent else (),
        plain(sibling),
        plain(sibling_link),
        marks(item),
        marks(link),
    )
