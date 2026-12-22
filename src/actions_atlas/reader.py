"""Turns a repository folder into a `Model`."""

from pathlib import Path, PurePosixPath

from . import _gitinfo
from ._discovery import discover
from ._handoffs import Engine
from ._references import Resolver, build_used_by
from ._rules import find_config, load_rules
from .model import Action, Model


def read_repository(root: Path, repository: str | None = None, config: Path | None = None) -> Model:
    """Read the actions and workflows of a repository folder into a model.

    Args:
        root: The repository folder.
        repository: `owner/name`, used to recognise the repository's own references. Defaults to
            the `origin` remote of the folder.
        config: Handoff rules file. Defaults to the config file at the repository root, if any.

    Returns:
        The model. A file that cannot be read is listed in `skipped` and never fails the run.

    Raises:
        ConfigError: The config file is invalid.
    """
    root = root.resolve()
    found = discover(root)
    repository = repository or _gitinfo.repository_name(root)
    resolver = Resolver(repository, _action_dirs(found.actions), set(found.workflows))
    rules = load_rules(config or find_config(root))
    engine = Engine(found.actions, found.workflows, resolver, rules)
    for key, workflow in found.workflows.items():
        workflow.handoffs = engine.handoffs(key)
    return Model(
        repository=repository,
        version=_gitinfo.latest_version(root),
        ref=_gitinfo.commit_sha(root),
        actions=found.actions,
        workflows=found.workflows,
        used_by=build_used_by(resolver, found.actions, found.workflows),
        skipped=found.skipped,
    )


def _action_dirs(actions: dict[str, Action]) -> dict[str, str]:
    """Map the repository-relative folder of each action (empty for a root action) to its key."""
    dirs = {}
    for key, action in actions.items():
        folder = PurePosixPath(action.source).parent.as_posix()
        dirs["" if folder == "." else folder] = key
    return dirs
