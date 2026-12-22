"""Resolution of `uses:` references to the actions and workflows of the same repository."""

import posixpath
import re
from collections import defaultdict
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from typing import Any

from .model import Action, RefKind, Workflow, YamlMapping

WORKFLOWS_DIR = ".github/workflows"

_WORKFLOW_PATH = re.compile(rf"^{re.escape(WORKFLOWS_DIR)}/([^/]+)\.ya?ml$")


@dataclass(frozen=True, slots=True)
class Reference:
    """A local action or workflow, by its key in the model."""

    kind: RefKind
    key: str

    def __str__(self) -> str:
        """Spell the reference as `action:<key>` or `workflow:<key>`, the keys of `used_by`."""
        return f"{self.kind}:{self.key}"

    @classmethod
    def parse(cls, text: str) -> "Reference":
        """Read back the `kind:key` spelling of `__str__`.

        Raises:
            ValueError: The text has no known kind before its first colon.
        """
        kind, _, key = text.partition(":")
        return cls(RefKind(kind), key)


def local_path(uses: str, repository: str | None) -> str | None:
    """Return the repository-relative path a `uses` value points to.

    Args:
        uses: The value of a `uses` key.
        repository: `owner/name` of the repository being read, if known.

    Returns:
        The path, empty for the repository root, or None when the value is not local: an
        action of another repository, a `docker://` image, or an `owner/repo` reference while
        the repository name is unknown.
    """
    if uses.startswith("./") or uses == ".":
        return _normalise(uses)
    if repository is None or uses.startswith("docker://"):
        return None
    target = uses.partition("@")[0]
    owner_and_repo = "/".join(target.split("/")[:2])
    if owner_and_repo.lower() != repository.lower():
        return None
    return _normalise("/".join(target.split("/")[2:]))


def _normalise(path: str) -> str:
    """Collapse `.`/`..` segments and surrounding slashes; the repository root becomes empty."""
    normal = posixpath.normpath(path or ".")
    return "" if normal == "." else normal.strip("/")


class Resolver:
    """Maps a `uses` value to a local action or workflow of the repository being read."""

    def __init__(
        self, repository: str | None, action_dirs: Mapping[str, str], workflows: set[str]
    ) -> None:
        """Create a resolver.

        Args:
            repository: `owner/name` of the repository, if known.
            action_dirs: Repository-relative folder of each action (empty for a root action) to
                its key.
            workflows: Keys of the workflows that were read.
        """
        self._repository = repository
        self._action_dirs = action_dirs
        self._workflows = workflows

    def resolve(self, uses: Any) -> Reference | None:
        """Return the local target of a `uses` value, or None when it has none.

        A reference to a workflow or action that was not read, or a value that is not text,
        resolves to None.
        """
        if not isinstance(uses, str):
            return None
        path = local_path(uses.strip(), self._repository)
        if path is None:
            return None
        workflow = _WORKFLOW_PATH.match(path)
        if workflow:
            key = workflow.group(1)
            return Reference(RefKind.WORKFLOW, key) if key in self._workflows else None
        key = self._action_dirs.get(path)
        return Reference(RefKind.ACTION, key) if key is not None else None


def iter_uses(container: Any) -> Iterator[Any]:
    """Yield every `uses` of a job (its own and its steps') or of a composite action's `runs`."""
    if not isinstance(container, dict):
        return
    if "uses" in container:
        yield container["uses"]
    steps = container.get("steps")
    if isinstance(steps, list):
        for step in steps:
            if isinstance(step, dict) and "uses" in step:
                yield step["uses"]


def build_used_by(
    resolver: Resolver, actions: Mapping[str, Action], workflows: Mapping[str, Workflow]
) -> dict[str, list[str]]:
    """Map each local action and workflow to the ones that use it.

    Returns:
        `action:<key>` or `workflow:<key>` to its sorted users, ordered by target. A unit using
        itself does not count as a user.
    """
    users: defaultdict[str, set[str]] = defaultdict(set)
    for key, action in actions.items():
        _record_users(resolver, [action.runs], Reference(RefKind.ACTION, key), users)
    for key, workflow in workflows.items():
        _record_users(
            resolver, list(workflow.jobs.values()), Reference(RefKind.WORKFLOW, key), users
        )
    return {target: sorted(found) for target, found in sorted(users.items())}


def _record_users(
    resolver: Resolver,
    containers: list[YamlMapping],
    user: Reference,
    users: defaultdict[str, set[str]],
) -> None:
    """Add `user` to every local target that one of the containers uses."""
    for container in containers:
        for uses in iter_uses(container):
            target = resolver.resolve(uses)
            if target is not None and target != user:
                users[str(target)].add(str(user))
