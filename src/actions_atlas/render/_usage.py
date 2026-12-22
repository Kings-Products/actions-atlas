"""Usage snippets: the YAML a caller pastes to use an action or a reusable workflow."""

from __future__ import annotations

import re
from collections.abc import Sequence
from typing import Any

from markupsafe import Markup, escape

from ._context import SiteContext
from ._text import mapping, show
from ._views import CodeBlock

COLLAPSE_ABOVE = 8
_PERMISSION_RANK = {"none": 0, "read": 1, "write": 2}
_KEY_LINE = re.compile(r"^(\s*(?:- )?)([A-Za-z0-9_.-]+)(:)(.*)$")
_ZERO_VALUES = {"boolean": "false", "number": "0"}


def highlight_line(line: str) -> Markup:
    """Wrap the key and the trailing comment of one YAML line in spans."""
    comment = ""
    if line.lstrip().startswith("#"):
        at = line.find("#")
        line, comment = line[:at], line[at:]
    elif " #" in line:
        at = line.find(" #")
        line, comment = line[:at], line[at:]
    found = _KEY_LINE.match(line)
    if found:
        indent, key, colon, rest = found.groups()
        html = Markup('{}<span class="tk">{}</span>{}{}').format(indent, key, colon, rest)
    else:
        html = escape(line)
    if comment:
        html += Markup('<span class="tc">{}</span>').format(comment)
    return html


def code_block(
    block_id: str,
    title: str,
    head: Sequence[str],
    with_header: str = "",
    required: Sequence[str] = (),
    optional: Sequence[str] = (),
    tail: Sequence[str] = (),
) -> CodeBlock:
    """Highlight a snippet and fold its optional lines when there are many.

    Args:
        block_id: DOM id of the `<code>` element, used by the copy button.
        title: Heading of the snippet.
        head: Lines before the inputs.
        with_header: Line that introduces the inputs (for example `with:`).
        required: Input lines that are always shown.
        optional: Commented input lines; collapsed above `COLLAPSE_ABOVE`.
        tail: Lines after the inputs.
    """
    collapse = len(optional) > COLLAPSE_ABOVE
    chunks: list[tuple[list[str], bool]] = [(list(head), False)]
    if required:
        chunks.append(([with_header, *required], False))
    if optional:
        lead = [] if required else [with_header]
        chunks.append(([*lead, *optional], collapse))
    chunks.append((list(tail), False))

    parts = []
    first = True
    for lines, folded in chunks:
        if not lines:
            continue
        body = Markup("").join(
            Markup("{}{}").format("" if (first and index == 0) else "\n", highlight_line(line))
            for index, line in enumerate(lines)
        )
        first = False
        parts.append(Markup('<span class="opt" hidden>{}</span>').format(body) if folded else body)
    return CodeBlock(
        id=block_id,
        title=title,
        html=Markup("").join(parts),
        hidden_count=len(optional) if collapse else 0,
    )


def _zero(spec: dict[str, Any]) -> str:
    return _ZERO_VALUES.get(str(spec.get("type")), '""')


def _input_lines(inputs: dict[str, Any], indent: int) -> tuple[list[str], list[str]]:
    """Required and optional lines of the `with:` block of a caller."""
    pad = " " * indent
    required, optional = [], []
    for name, raw in inputs.items():
        spec = mapping(raw)
        if spec.get("required"):
            required.append(f"{pad}{name}: {_zero(spec)}  # required")
        elif "default" in spec:
            optional.append(f"{pad}# {name}: {show(spec['default'])}")
        else:
            optional.append(f"{pad}# {name}:")
    return required, optional


def action_usage(ctx: SiteContext, block_id: str, title: str, key: str) -> CodeBlock:
    """The `uses:` step that calls a local action, with its inputs."""
    required, optional = _input_lines(ctx.model.actions[key].inputs, 4)
    return code_block(
        block_id,
        title,
        [f"- uses: {ctx.action_reference(key)}"],
        "  with:",
        required,
        optional,
    )


def permission_union(workflow: Any) -> dict[str, str]:
    """The highest level of each permission scope across the workflow and its jobs."""
    union: dict[str, str] = {}
    sources = [
        workflow.permissions,
        *(mapping(job).get("permissions") for job in workflow.jobs.values()),
    ]
    for source in sources:
        for scope, level in mapping(source).items():
            if _PERMISSION_RANK.get(level, 0) > _PERMISSION_RANK.get(union.get(scope, "none"), 0):
                union[scope] = level
    return union


def workflow_usage(ctx: SiteContext, block_id: str, key: str) -> CodeBlock:
    """The caller job of a reusable workflow, with its inputs and secrets."""
    workflow = ctx.model.workflows[key]
    call = mapping(mapping(workflow.on).get("workflow_call"))
    head = ["jobs:", f"  {key}:", f"    uses: {ctx.workflow_reference(key)}"]
    permissions = permission_union(workflow)
    if permissions:
        head += ["    permissions:", *(f"      {k}: {v}" for k, v in permissions.items())]
    required, optional = _input_lines(mapping(call.get("inputs")), 6)
    return code_block(
        block_id, "Caller job", head, "    with:", required, optional, _secret_lines(call)
    )


def _secret_lines(call: dict[str, Any]) -> list[str]:
    secrets = mapping(call.get("secrets"))
    if not secrets:
        return []
    lines = ["    secrets:"]
    for name, raw in secrets.items():
        reference = "${{ secrets." + name.upper().replace("-", "_") + " }}"
        if mapping(raw).get("required"):
            lines.append(f"      {name}: {reference}  # required")
        else:
            lines.append(f"      # {name}: {reference}")
    return lines
