"""Resolution of `uses:` references to the actions and workflows of the same repository."""

from __future__ import annotations

import posixpath
import re
from typing import Any

WORKFLOWS_DIR = ".github/workflows"
_WORKFLOW_PATH = re.compile(rf"^{re.escape(WORKFLOWS_DIR)}/([^/]+)\.ya?ml$")


def _clean(path: str) -> str:
    normal = posixpath.normpath(path or ".")
    return "" if normal == "." else normal.strip("/")


def local_path(uses: str, repository: str | None) -> str | None:
    """Repository-relative path a `uses` value points to, or None when it is not local."""
    if uses.startswith("./") or uses == ".":
        return _clean(uses)
    if repository is None or uses.startswith("docker://"):
        return None
    target = uses.partition("@")[0]
    owner_repo = "/".join(target.split("/")[:2])
    if owner_repo.lower() != repository.lower():
        return None
    return _clean("/".join(target.split("/")[2:]))


class Resolver:
    """Maps a `uses` value to `action:<key>` or `workflow:<key>` of this repository."""

    def __init__(self, repository: str | None, action_dirs: dict[str, str], workflows: set[str]):
        self._repository = repository
        self._action_dirs = action_dirs
        self._workflows = workflows

    def resolve(self, uses: Any) -> str | None:
        if not isinstance(uses, str):
            return None
        path = local_path(uses.strip(), self._repository)
        if path is None:
            return None
        found = _WORKFLOW_PATH.match(path)
        if found:
            return f"workflow:{found.group(1)}" if found.group(1) in self._workflows else None
        key = self._action_dirs.get(path)
        return f"action:{key}" if key is not None else None


def iter_uses(container: Any):
    """Yield every `uses` of a job (its own and its steps') or of a composite action."""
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
    resolver: Resolver, actions: dict[str, Any], workflows: dict[str, Any]
) -> dict[str, list[str]]:
    used: dict[str, set[str]] = {}

    def record(containers: list[Any], user: str) -> None:
        for container in containers:
            for uses in iter_uses(container):
                target = resolver.resolve(uses)
                if target is not None and target != user:
                    used.setdefault(target, set()).add(user)

    for key, action in actions.items():
        record([action.runs], f"action:{key}")
    for key, workflow in workflows.items():
        record(list(workflow.jobs.values()), f"workflow:{key}")
    return {target: sorted(users) for target, users in sorted(used.items())}
