"""Page paths and the links between pages."""

from __future__ import annotations

import posixpath
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass
from urllib.parse import quote

from yaml2flow import TrustedLink

from ._names import ROOT_ACTION_KEY

INDEX_PATH = "index.html"
ASSETS_DIR = "assets"
_ROOT_ACTION_PAGE = "repository-root"


class PageIndex:
    """Maps the keys of actions and workflows to the paths of their pages.

    Every key keeps the path `<folder>/<key>.html` unless that file would be written twice: two
    keys that differ only by case or Unicode normalisation (one file on a case-insensitive file
    system), or a key whose path is also a folder of another page. The key that sorts later
    then gets a flat path with a numeric suffix. The root action is always placed last. With
    `markdown`, the Markdown copy beside each page has to be free too.
    """

    def __init__(
        self, action_keys: Iterable[str], workflow_keys: Iterable[str], markdown: bool = False
    ) -> None:
        self._actions = _assign_paths("actions", action_keys, ROOT_ACTION_KEY, markdown)
        self._workflows = _assign_paths("workflows", workflow_keys, None, markdown)

    def action(self, key: str) -> str:
        """Path of the page of an action."""
        return self._actions[key]

    def workflow(self, key: str) -> str:
        """Path of the page of a workflow."""
        return self._workflows[key]

    def has_action(self, key: str) -> bool:
        """Whether the repository has an action with this key."""
        return key in self._actions

    def has_workflow(self, key: str) -> bool:
        """Whether the repository has a workflow with this key."""
        return key in self._workflows


def markdown_path(path: str) -> str:
    """Path of the Markdown copy of a page; any other path is returned as it is."""
    stem, extension = posixpath.splitext(path)
    return f"{stem}.md" if extension == ".html" else path


def _assign_paths(
    folder: str, keys: Iterable[str], root: str | None, markdown: bool
) -> dict[str, str]:
    """Give every key a distinct page path, keeping `<folder>/<key>.html` when it is free."""
    ordered = sorted(keys, key=lambda key: (key == root, key))
    taken = _TakenPaths()

    def claim(path: str) -> bool:
        return taken.claim(path, *([markdown_path(path)] if markdown else []))

    paths: dict[str, str] = {}
    pending = []
    for key in ordered:
        stem = _ROOT_ACTION_PAGE if key == root else key
        if claim(f"{folder}/{stem}.html"):
            paths[key] = f"{folder}/{stem}.html"
        else:
            pending.append((key, stem))
    for key, stem in pending:
        stem = stem.replace("/", "_")
        number = 2
        while not claim(f"{folder}/{stem}-{number}.html"):
            number += 1
        paths[key] = f"{folder}/{stem}-{number}.html"
    return paths


class _TakenPaths:
    """The page paths handed out so far, compared the way a case-insensitive file system does."""

    def __init__(self) -> None:
        self._files: set[str] = set()
        self._folders: set[str] = set()

    def claim(self, *paths: str) -> bool:
        """Take the paths unless one equals a taken file or is a folder of one, or the reverse."""
        folded = [unicodedata.normalize("NFC", path).casefold() for path in paths]
        parents = {parent for path in folded for parent in _parents(path)}
        if any(path in self._files or path in self._folders for path in folded):
            return False
        if parents & self._files:
            return False
        self._files.update(folded)
        self._folders |= parents
        return True


def _parents(path: str) -> Iterable[str]:
    parts = path.split("/")[:-1]
    return ("/".join(parts[:count]) for count in range(1, len(parts) + 1))


@dataclass(frozen=True)
class PageLinks:
    """Builds links as seen from one page.

    Links are relative to the page, so the site works from a folder, `file://` or any sub-path;
    with a base URL they are absolute instead.
    """

    pages: PageIndex
    here: str
    base_url: str | None = None

    def to(self, path: str) -> str:
        """Link to a path inside the site."""
        if self.base_url is not None:
            # The operator chose the base URL, so the graph keeps it whatever its form.
            return TrustedLink(f"{self.base_url.rstrip('/')}/{quote(path)}")
        return quote(posixpath.relpath(path, posixpath.dirname(self.here) or "."))

    def action(self, key: str) -> str:
        """Link to the page of an action."""
        return self.to(self.pages.action(key))

    def workflow(self, key: str) -> str:
        """Link to the page of a workflow."""
        return self.to(self.pages.workflow(key))

    def index(self) -> str:
        """Link to the catalog."""
        return self.to(INDEX_PATH)

    def asset(self, name: str) -> str:
        """Link to a file of the assets folder."""
        return self.to(f"{ASSETS_DIR}/{name}")
