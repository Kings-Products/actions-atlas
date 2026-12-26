"""Turns a repository folder into a `Model`."""

from pathlib import Path, PurePosixPath

from . import _gitinfo
from ._discovery import discover
from ._handoffs import Engine, ScanError
from ._references import Resolver, build_used_by
from ._requirements import find_requirements
from ._rules import Config, Rule, bind_actions, find_config, load_config
from .model import Action, Model, Skipped, SkippedKind, Workflow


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
        ConfigError: The config file is invalid, or a rule names an action that does not exist or
            is ambiguous.
    """
    root = root.resolve()
    return read_with_config(root, load_config(config or find_config(root)), repository)


def read_with_config(root: Path, settings: Config, repository: str | None = None) -> Model:
    """`read_repository` for a caller that already loaded the config file and needs it too.

    A config given as a pipe can be read only once.
    """
    root = root.resolve()
    found = discover(root, settings.exclude)
    repository = repository or _gitinfo.repository_name(root)
    rules = bind_actions(
        settings.rules,
        found.actions,
        (item.path for item in found.skipped if item.kind is SkippedKind.ACTION),
    )
    for action in found.actions.values():
        action.requirements = find_requirements(action)
    workflows, skipped = dict(found.workflows), list(found.skipped)
    resolver = _attach_handoffs(found.actions, workflows, skipped, repository, rules)
    return Model(
        repository=repository,
        version=_gitinfo.latest_version(root),
        ref=_gitinfo.commit_sha(root),
        actions=found.actions,
        workflows=workflows,
        used_by=build_used_by(resolver, found.actions, workflows),
        skipped=skipped,
    )


def _attach_handoffs(
    actions: dict[str, Action],
    workflows: dict[str, Workflow],
    skipped: list[Skipped],
    repository: str | None,
    rules: tuple[Rule, ...],
) -> Resolver:
    """Compute the handoffs of every workflow, moving one that cannot be read to `skipped`.

    Returns:
        The resolver built for the workflows that remain.
    """
    while True:
        resolver = Resolver(repository, _action_dirs(actions), set(workflows))
        engine = Engine(actions, workflows, resolver, rules, repository)
        try:
            for key, workflow in workflows.items():
                workflow.handoffs = engine.handoffs(key)
        except ScanError as error:
            broken = workflows.pop(error.key)
            skipped.append(Skipped(broken.source, SkippedKind.WORKFLOW, str(error)))
        else:
            return resolver


def _action_dirs(actions: dict[str, Action]) -> dict[str, str]:
    """Map the repository-relative folder of each action (empty for a root action) to its key."""
    dirs = {}
    for key, action in actions.items():
        folder = PurePosixPath(action.source).parent.as_posix()
        dirs["" if folder == "." else folder] = key
    return dirs
