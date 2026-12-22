"""Page paths and the links between pages."""

from __future__ import annotations

import posixpath
from collections.abc import Iterable
from dataclasses import dataclass
from urllib.parse import quote

INDEX_PATH = "index.html"
ASSETS_DIR = "assets"
_ROOT_ACTION_KEY = "."
_ROOT_ACTION_PAGE = "repository-root"


class PageIndex:
    """Maps the keys of actions and workflows to the paths of their pages."""

    def __init__(self, action_keys: Iterable[str], workflow_keys: Iterable[str]) -> None:
        action_keys = list(action_keys)
        taken = set(action_keys)
        stem = _ROOT_ACTION_PAGE
        while stem in taken:
            stem = f"{stem}_"
        self._actions = {
            key: f"actions/{stem if key == _ROOT_ACTION_KEY else key}.html" for key in action_keys
        }
        self._workflows = {key: f"workflows/{key}.html" for key in workflow_keys}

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
            return f"{self.base_url.rstrip('/')}/{quote(path)}"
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
