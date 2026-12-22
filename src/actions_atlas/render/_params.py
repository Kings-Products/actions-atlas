"""Rows of the inputs, outputs and secrets tables."""

from __future__ import annotations

from collections import Counter
from typing import Any

from markupsafe import Markup

from ..model import Requirement, RequirementKind
from ._context import SiteContext
from ._links import PageLinks
from ._names import dom_id
from ._text import is_required, mapping, show, text_of
from ._views import (
    InputGroup,
    InputsFiltered,
    InputsSingle,
    InputsTable,
    OutputsBody,
    ParamRow,
    RequirementGroup,
    RequirementItem,
    RequirementsBody,
    SecretsBody,
)

TABLE_LIMIT = 15
GROUP_MIN_SIZE = 3
GENERAL_GROUP = "General"
_READ_BY_STEPS = "Read from the environment by the steps of the action."
_REQUIREMENT_LABELS = {
    RequirementKind.ENV: "Environment variable",
    RequirementKind.PERMISSION: "Token permission",
}


def _prose(
    ctx: SiteContext, spec: dict[str, Any], field: str, links: PageLinks, own_key: str
) -> Markup | None:
    text = text_of(spec.get(field))
    return ctx.prose.inline(text, links, (own_key,)) if text else None


def input_row(
    ctx: SiteContext, page_id: str, name: str, spec: Any, links: PageLinks, own_key: str
) -> ParamRow:
    """One input of an action or workflow."""
    spec = mapping(spec)
    return ParamRow(
        id=dom_id(page_id, "input", name),
        name=name,
        required=is_required(spec),
        type=text_of(spec.get("type")),
        default=show(spec["default"]) if "default" in spec else None,
        description=_prose(ctx, spec, "description", links, own_key),
        deprecation=_prose(ctx, spec, "deprecationMessage", links, own_key),
    )


def inputs_body(
    ctx: SiteContext,
    page_id: str,
    inputs: dict[str, Any],
    typed: bool,
    links: PageLinks,
    own_key: str,
) -> InputsSingle | InputsTable | InputsFiltered:
    """Pick the presentation of the inputs by their number: a definition, a table or a filter."""
    rows = [input_row(ctx, page_id, n, spec, links, own_key) for n, spec in inputs.items()]
    if len(rows) == 1:
        return InputsSingle(rows[0])
    if len(rows) <= TABLE_LIMIT:
        return InputsTable(
            typed=typed,
            required=tuple(r for r in rows if r.required),
            optional=tuple(r for r in rows if not r.required),
        )
    return InputsFiltered(
        id=f"{page_id}-inputs",
        typed=typed,
        total=len(rows),
        groups=_prefix_groups(page_id, rows),
        types=_type_counts(rows) if typed else (),
    )


def _prefix(name: str) -> str:
    return name.split("-")[0]


def _prefix_groups(page_id: str, rows: list[ParamRow]) -> tuple[InputGroup, ...]:
    """Group rows by the part of the name before the first dash, when three or more share it."""
    counts = Counter(_prefix(r.name) for r in rows)
    grouped = sorted(
        p
        for p, n in counts.items()
        if n >= GROUP_MIN_SIZE and any("-" in r.name for r in rows if _prefix(r.name) == p)
    )
    general = [r for r in rows if _prefix(r.name) not in grouped]
    named = [(GENERAL_GROUP, general)] if general else []
    named += [(f"{p}-*", [r for r in rows if _prefix(r.name) == p]) for p in grouped]
    return tuple(
        InputGroup(id=f"{page_id}-g{index}", label=label, rows=tuple(group))
        for index, (label, group) in enumerate(named)
    )


def _type_counts(rows: list[ParamRow]) -> tuple[tuple[str, int], ...]:
    counts = Counter(r.type for r in rows if r.type)
    return tuple(sorted(counts.items(), key=lambda item: -item[1]))


def outputs_body(
    ctx: SiteContext, page_id: str, outputs: dict[str, Any], links: PageLinks, own_key: str
) -> OutputsBody:
    """Rows of an outputs table."""
    rows = []
    for name, spec in outputs.items():
        spec = mapping(spec)
        value = text_of(spec.get("value"))
        rows.append(
            ParamRow(
                id=dom_id(page_id, "output", name),
                name=name,
                value=value,
                description=_prose(ctx, spec, "description", links, own_key),
            )
        )
    return OutputsBody(tuple(rows))


def secrets_body(
    ctx: SiteContext, page_id: str, secrets: dict[str, Any], links: PageLinks, own_key: str
) -> SecretsBody:
    """Rows of a secrets table."""
    rows = []
    for name, spec in secrets.items():
        spec = mapping(spec)
        rows.append(
            ParamRow(
                id=dom_id(page_id, "secret", name),
                name=name,
                required=is_required(spec),
                description=_prose(ctx, spec, "description", links, own_key),
            )
        )
    return SecretsBody(tuple(rows))


def requirements_body(
    ctx: SiteContext,
    page_id: str,
    requirements: list[Requirement],
    links: PageLinks,
    own_key: str,
) -> RequirementsBody:
    """The requirements grouped by the sentence that states them, so it is shown only once."""
    by_sentence: dict[str, list[RequirementItem]] = {}
    for item in requirements:
        sentence = item.text or _READ_BY_STEPS
        by_sentence.setdefault(sentence, []).append(
            RequirementItem(
                id=dom_id(page_id, "requirement", item.name),
                name=item.name,
                label=_REQUIREMENT_LABELS[item.kind],
            )
        )
    return RequirementsBody(
        tuple(
            RequirementGroup(tuple(items), ctx.prose.inline(sentence, links, (own_key,)))
            for sentence, items in by_sentence.items()
        )
    )
