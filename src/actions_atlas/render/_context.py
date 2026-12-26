"""State shared by every page builder of one site build."""

from __future__ import annotations

import posixpath
import re
from dataclasses import dataclass
from enum import StrEnum
from typing import Any
from urllib.parse import quote

from .._references import Resolver
from ..model import Model, WorkflowScope
from ._links import PageIndex, PageLinks
from ._names import ROOT_ACTION_KEY, group_actions
from ._options import SiteOptions, resolve_ref
from ._text import Prose

_EXTERNAL_REPOSITORY = re.compile(r"^([^/@\s]+)/([^/@\s]+)")
_DEPRECATED = "Deprecated"
_EXPLICIT_REPLACEMENT = re.compile(
    r"(?<!\bnot )(?<!n't )(?<!n\u2019t )(?<!\bnever )(?<!\bno longer )"
    r"\b(?:use|replaced by|superseded by|in favou?r of|migrate to|switch to)\s+(?:the\s+)?"
    r"(?:`([^`]+)`|([\w./-]+))",
    re.IGNORECASE,
)


class UsesKind(StrEnum):
    """What a `uses:` value points to."""

    ACTION = "action"
    WORKFLOW = "workflow"
    EXTERNAL = "external"


@dataclass(frozen=True)
class Uses:
    """A resolved `uses:` value: a key of this repository, or the URL of an external repository."""

    kind: UsesKind
    target: str | None


@dataclass(frozen=True)
class WorkflowGroup:
    """Workflows listed together under one title, in name order."""

    id: str
    """Anchor of the group in the catalog."""
    title: str
    noun: str
    """What one workflow of the group is called."""
    keys: tuple[str, ...]


@dataclass(frozen=True)
class SiteContext:
    """The model plus what the pages derive from it once."""

    model: Model
    options: SiteOptions
    site_name: str
    ref: str
    pages: PageIndex
    prose: Prose
    resolver: Resolver
    deprecated: frozenset[str]
    folders: dict[str, list[str]]
    top_level: list[str]
    workflow_groups: tuple[WorkflowGroup, ...]

    @classmethod
    def create(cls, model: Model, options: SiteOptions, folder_name: str) -> SiteContext:
        """Prepare the shared state.

        Args:
            model: The read repository.
            options: Build options.
            folder_name: Name of the repository folder, used when the repository name is unknown.
        """
        pages = PageIndex(model.actions, model.workflows, options.llms)
        folders, top_level = group_actions(list(model.actions))
        repo_dirs = {posixpath.dirname(a.source): key for key, a in model.actions.items()}
        return cls(
            model=model,
            options=options,
            site_name=options.site_name or _site_name(model.repository, folder_name),
            ref=resolve_ref(model, options),
            pages=pages,
            prose=Prose(pages, [*model.actions, *model.workflows]),
            resolver=Resolver(model.repository, repo_dirs, set(model.workflows)),
            folders=folders,
            top_level=top_level,
            workflow_groups=_group_workflows(model),
            deprecated=frozenset(
                key
                for key, action in model.actions.items()
                if (action.description or "").startswith(_DEPRECATED)
            ),
        )

    def links(self, here: str) -> PageLinks:
        """Link builder for the page at `here`."""
        return PageLinks(self.pages, here, self.options.base_url)

    def resolve_uses(self, uses: Any) -> Uses:
        """Classify a `uses:` value as an action, a workflow or an external repository."""
        local = self.resolver.resolve(uses)
        if local:
            return Uses(UsesKind(local.kind.value), local.key)
        found = _EXTERNAL_REPOSITORY.match(uses) if isinstance(uses, str) else None
        if found and not uses.startswith(("docker://", ".")):
            return Uses(UsesKind.EXTERNAL, f"https://github.com/{found.group(1)}/{found.group(2)}")
        return Uses(UsesKind.EXTERNAL, None)

    def source_url(self, source: str) -> str | None:
        """Link to a file on GitHub, or None when the repository is unknown."""
        if not self.model.repository or not self.options.source_links:
            return None
        return f"https://github.com/{self.model.repository}/blob/{quote(self.ref)}/{quote(source)}"

    def action_reference(self, key: str) -> str:
        """The `uses:` value that calls an action."""
        return self._reference(posixpath.dirname(self.model.actions[key].source))

    def workflow_reference(self, key: str) -> str:
        """The `uses:` value that calls a reusable workflow."""
        return self._reference(self.model.workflows[key].source)

    def _reference(self, path: str) -> str:
        if not self.model.repository:
            return f"./{path}"
        joined = f"{self.model.repository}/{path}" if path else self.model.repository
        return f"{joined}@{self.ref}"

    def workflow_noun(self, key: str) -> str:
        """What the pages call a workflow: the noun of the group it is listed in."""
        return next(group.noun for group in self.workflow_groups if key in group.keys)

    def is_deprecated(self, key: str) -> bool:
        """Whether the description of an action starts with "Deprecated"."""
        return key in self.deprecated

    def replacement_of(self, key: str) -> str | None:
        """The action a deprecated action's description names as its replacement.

        Only an explicit mention counts: "use X", "replaced by X", "superseded by X", "in favour
        of X", "migrate to X" or "switch to X", with X a bare word or a `code span` that is the key
        of another action of the repository. A key that merely appears in the text, a code span
        with no such phrase before it, and a negated mention ("do not use X") do not.
        """
        description = self.model.actions[key].description or ""
        for found in _EXPLICIT_REPLACEMENT.finditer(description):
            name = (found.group(1) or found.group(2)).strip().rstrip(".")
            if name not in (key, ROOT_ACTION_KEY) and name in self.model.actions:
                return name
        return None


def _group_workflows(model: Model) -> tuple[WorkflowGroup, ...]:
    """Split the workflows by scope; a repository that shares none keeps one plain group."""
    shared, own = (
        tuple(sorted(key for key, workflow in model.workflows.items() if workflow.scope == scope))
        for scope in (WorkflowScope.SHARED, WorkflowScope.REPOSITORY)
    )
    if not shared:
        return (WorkflowGroup("c-workflows", "Workflows", "Workflow", own),) if own else ()
    groups = (
        WorkflowGroup("c-shared-workflows", "Shared workflows", "Shared workflow", shared),
        WorkflowGroup("c-repository-workflows", "Repository workflows", "Repository workflow", own),
    )
    return tuple(group for group in groups if group.keys)


def _site_name(repository: str | None, folder_name: str) -> str:
    return repository.split("/", 1)[1] if repository else folder_name
