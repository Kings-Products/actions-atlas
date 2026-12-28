"""What the caller of an action must provide besides its inputs, read from its description.

Precision matters more than recall: an item is listed only when a sentence states the need without
doubt, and anything that could be read otherwise is left out.
"""

import re
from collections.abc import Iterator

from .model import Action, Requirement, RequirementKind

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
_NEGATORS = frozenset({"not", "no", "never", "without", "nothing", "none", "neither"})
_NEGATION_WINDOW = 60
"""Characters before a need word that are searched for a negator (its last three words count)."""
# The dot of "e.g." or "i.e." does not end a sentence.
_SENTENCE_END = re.compile(r"(?<=[.!?])(?<!\b[Ee]\.g\.)(?<!\b[Ii]\.e\.)\s+(?=[A-Z`'\"(\[<])")
_CLAUSE_BREAK = re.compile(
    r";|,\s+not\b|\bbut\s+not\b|,\s+then\b|\b(?:that|which|who)\b|\band\s+(?:sets|exports|writes)\b",
    re.IGNORECASE,
)


def find_requirements(action: Action) -> list[Requirement]:
    """The requirements the description states, in order, each once with its sentence."""
    found: dict[tuple[RequirementKind, str], Requirement] = {}
    for requirement in _from_description(action.description):
        found.setdefault((requirement.kind, requirement.name.upper()), requirement)
    return list(found.values())


def _from_description(description: str | None) -> Iterator[Requirement]:
    """Names that follow an un-negated need word, up to the end of its clause."""
    for sentence in _SENTENCE_END.split(" ".join((description or "").split())):
        for clause in _CLAUSE_BREAK.split(sentence):
            stated = _after_need(clause)
            if stated is None:
                continue
            if _ENVIRONMENT_WORD.search(stated):
                for name in _VARIABLE.findall(stated):
                    yield Requirement(RequirementKind.ENV, name, sentence)
            for scope, level in _PERMISSION.findall(stated):
                yield Requirement(RequirementKind.PERMISSION, f"{scope}: {level}", sentence)


def _after_need(clause: str) -> str | None:
    """The text after the first need word that is not negated, or None when there is none.

    A need word is negated by a negator among the three words before it or the word after it.
    Each match looks at a bounded slice, so the cost stays linear in the length of the text.
    """
    for match in _NEED.finditer(clause):
        before = clause[max(0, match.start() - _NEGATION_WINDOW) : match.start()].lower().split()
        after = clause[match.end() : match.end() + _NEGATION_WINDOW].lower().split()
        words = before[-3:] + after[:1]
        if not any(
            word.strip(",.;:()") in _NEGATORS or word.endswith(("n't", "n\u2019t"))
            for word in words
        ):
            return clause[match.end() :]
    return None
