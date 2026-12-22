"""What the caller of an action must provide besides its inputs, read from two sources only.

Precision matters more than recall: an item is listed only when the action's own words or its own
steps leave no doubt, and anything that could be explained otherwise is left out.
"""

import re
from collections.abc import Iterator
from typing import Any

from .model import Action, ActionType, Requirement, RequirementKind

_TOKEN_SCOPES = (
    "actions",
    "artifact-metadata",
    "attestations",
    "checks",
    "contents",
    "deployments",
    "discussions",
    "id-token",
    "issues",
    "models",
    "packages",
    "pages",
    "pull-requests",
    "repository-projects",
    "security-events",
    "statuses",
)
_PERMISSION = re.compile(r"(?<![\w-])(" + "|".join(_TOKEN_SCOPES) + r")\s*:\s*(read|write)\b")
_VARIABLE = re.compile(r"(?<!\w)[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+(?!\w)")
_ENVIRONMENT_WORD = re.compile(r"\b(?:environment|env)\b", re.IGNORECASE)
_NEED = re.compile(r"\b(?:needs|requires|expects|must have)\b", re.IGNORECASE)
_NEGATORS = frozenset({"not", "no", "never", "without", "nothing", "none"})
_SENTENCE_END = re.compile(r"(?<=[.!?])\s+(?=[A-Z`'\"(\[<])")
_EXPRESSION = re.compile(r"\$\{\{(.*?)\}\}", re.DOTALL)
_ENV_READ = re.compile(r"(?<![\w.-])env\.([A-Za-z_]\w*)")
_RUNNER_PROVIDED = re.compile(r"(?:GITHUB_|RUNNER_).*|CI", re.IGNORECASE)
_NOT_READ_KEYS = frozenset({"if", "name", "id"})


def find_requirements(action: Action) -> list[Requirement]:
    """The requirements of an action: the description's first, then what its steps read.

    An item found by both sources appears once, with the sentence of the description.
    """
    found: dict[tuple[RequirementKind, str], Requirement] = {}
    for requirement in [*_from_description(action.description), *_from_steps(action)]:
        found.setdefault((requirement.kind, requirement.name.upper()), requirement)
    return list(found.values())


def _from_description(description: str | None) -> Iterator[Requirement]:
    for sentence in _SENTENCE_END.split(" ".join((description or "").split())):
        if not _states_a_need(sentence):
            continue
        if _ENVIRONMENT_WORD.search(sentence):
            for name in dict.fromkeys(_VARIABLE.findall(sentence)):
                yield Requirement(RequirementKind.ENV, name, sentence)
        for scope, level in dict.fromkeys(_PERMISSION.findall(sentence)):
            yield Requirement(RequirementKind.PERMISSION, f"{scope}: {level}", sentence)


def _states_a_need(sentence: str) -> bool:
    """Whether a need word of the sentence is not negated by a word just before or after it."""
    for match in _NEED.finditer(sentence):
        before = sentence[: match.start()].lower().split()[-3:]
        after = sentence[match.end() :].lower().split()[:1]
        if not any(
            word.strip(",.;:()") in _NEGATORS or word.endswith("n't") for word in before + after
        ):
            return True
    return False


def _from_steps(action: Action) -> Iterator[Requirement]:
    """Variables a composite action reads as `${{ env.NAME }}` and nothing in it provides.

    Only steps up to the first one that calls another action are read: that action, local or
    external, could have exported the name to the steps after it.
    """
    steps = action.runs.get("steps")
    if action.type is not ActionType.COMPOSITE or not isinstance(steps, list):
        return
    steps = [step for step in steps if isinstance(step, dict)]
    first_call = next((i for i, step in enumerate(steps) if "uses" in step), len(steps) - 1)
    provided = _provided_names(steps)
    for name in dict.fromkeys(n for step in steps[: first_call + 1] for n in _env_reads(step)):
        if name.upper() not in provided and not _RUNNER_PROVIDED.fullmatch(name):
            yield Requirement(RequirementKind.ENV, name, None)


def _provided_names(steps: list[dict[str, Any]]) -> set[str]:
    """Names set by a step `env:`, or mentioned by a script that writes to `GITHUB_ENV`."""
    provided: set[str] = set()
    for step in steps:
        if isinstance(step.get("env"), dict):
            provided.update(str(name).upper() for name in step["env"])
        script = step.get("run")
        if isinstance(script, str) and "GITHUB_ENV" in script:
            provided.update(word.upper() for word in re.findall(r"\w+", script))
    return provided


def _env_reads(step: dict[str, Any]) -> Iterator[str]:
    """Names read as `env.NAME` in the expressions of a step, except as the left of a `||`."""
    for text in _strings(step):
        for expression in _EXPRESSION.findall(text):
            if "||" not in expression:
                yield from _ENV_READ.findall(expression)


def _strings(step: dict[str, Any]) -> Iterator[str]:
    for key, value in step.items():
        if key not in _NOT_READ_KEYS:
            yield from _walk(value)


def _walk(value: Any) -> Iterator[str]:
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for item in value.values():
            yield from _walk(item)
    elif isinstance(value, list):
        for item in value:
            yield from _walk(item)
