"""Turns a repository folder into a `Model`."""

from __future__ import annotations

from pathlib import Path, PurePosixPath

from actions_atlas import gitinfo
from actions_atlas.discovery import discover
from actions_atlas.handoffs import Engine
from actions_atlas.model import Action, Model
from actions_atlas.references import Resolver, build_used_by
from actions_atlas.rules import find_config, load_rules


def read_repository(root: Path, repository: str | None = None, config: Path | None = None) -> Model:
    """Read `root`. `repository` (owner/name) defaults to the origin remote; `config` to the
    config file at the repository root. Raises `ConfigError` for an invalid config."""
    root = root.resolve()
    actions, workflows, skipped = discover(root)
    repository = repository or gitinfo.repository_name(root)
    resolver = Resolver(repository, _action_dirs(actions), set(workflows))
    engine = Engine(actions, workflows, resolver, load_rules(config or find_config(root)))
    for key, workflow in workflows.items():
        workflow.handoffs = engine.handoffs(key)
    return Model(
        repository=repository,
        version=gitinfo.latest_version(root),
        ref=gitinfo.commit_sha(root),
        actions=actions,
        workflows=workflows,
        used_by=build_used_by(resolver, actions, workflows),
        skipped=skipped,
    )


def _action_dirs(actions: dict[str, Action]) -> dict[str, str]:
    """Repository-relative folder of each action (empty for a root action) -> its key."""
    dirs = {}
    for key, action in actions.items():
        folder = PurePosixPath(action.source).parent.as_posix()
        dirs["" if folder == "." else folder] = key
    return dirs
