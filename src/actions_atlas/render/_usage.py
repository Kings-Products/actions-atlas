"""Usage snippets: the YAML a caller pastes to use an action or a reusable workflow."""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from markupsafe import Markup, escape

from ..model import Workflow
from ._context import SiteContext
from ._text import is_required, mapping
from ._views import CodeBlock
from ._yaml_text import entry_lines

COLLAPSE_ABOVE = 8
_PERMISSION_RANK = {"none": 0, "read": 1, "write": 2}
_KEY_LINE = re.compile(r"^(\s*(?:- )?)([A-Za-z0-9_.-]+)(:)(.*)$")
_JOB_ID_UNSAFE = re.compile(r"[^A-Za-z0-9_-]+")
WRITE_ALL = "write-all"
READ_ALL = "read-all"
# Every scope `read-all` grants; `id-token` has no read level.
_READ_ALL_SCOPES = (
    "actions",
    "attestations",
    "checks",
    "contents",
    "deployments",
    "discussions",
    "issues",
    "models",
    "packages",
    "pages",
    "pull-requests",
    "repository-projects",
    "security-events",
    "statuses",
)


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


@dataclass(frozen=True)
class LineGroup:
    """The entries below one key of a snippet (`with:`, `secrets:`).

    Attributes:
        header: The key line, indented as it is written.
        required: Entries that are always active; each entry is its lines.
        optional: Entries written as comments; each entry is its lines.
    """

    header: str
    required: Sequence[Sequence[str]] = ()
    optional: Sequence[Sequence[str]] = ()


def code_block(block_id: str, title: str, head: Sequence[str], *groups: LineGroup) -> CodeBlock:
    """Highlight a snippet and fold its optional lines when there are many.

    A key with no active entry is commented out with its entries, so the snippet stays valid.

    Args:
        block_id: DOM id of the `<code>` element, used by the copy button.
        title: Heading of the snippet.
        head: Lines before the entries.
        *groups: The keys that hold entries, in order.
    """
    optional_count = sum(len(group.optional) for group in groups)
    collapse = optional_count > COLLAPSE_ABOVE
    chunks: list[tuple[list[str], bool]] = [(list(head), False)]
    for group in groups:
        required = [line for entry in group.required for line in entry]
        optional = [line for entry in group.optional for line in entry]
        if required:
            chunks.append(([group.header, *required], False))
        if optional:
            lead = [] if required else [_commented_header(group.header)]
            chunks.append(([*lead, *optional], collapse))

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
        text="\n".join(line for lines, _ in chunks for line in lines),
        hidden_count=optional_count if collapse else 0,
    )


def _commented_header(header: str) -> str:
    indent = len(header) - len(header.lstrip())
    return f"{header[:indent]}# {header[indent:]}"


def _zero(spec: dict[str, Any]) -> Any:
    """The placeholder of a required input with no default."""
    return {"boolean": False, "number": 0}.get(str(spec.get("type")), "")


def _input_lines(inputs: dict[str, Any], indent: int) -> tuple[list[list[str]], list[list[str]]]:
    """Required and optional lines of the `with:` block of a caller."""
    required: list[list[str]] = []
    optional: list[list[str]] = []
    for name, raw in inputs.items():
        spec = mapping(raw)
        if is_required(spec):
            value = spec["default"] if "default" in spec else _zero(spec)
            required.append(entry_lines(name, value, indent, note="required"))
        elif "default" in spec:
            optional.append(entry_lines(name, spec["default"], indent, commented=True))
        else:
            optional.append([f"{' ' * indent}# {name}:"])
    return required, optional


def action_usage(ctx: SiteContext, block_id: str, title: str, key: str) -> CodeBlock:
    """The `uses:` step that calls a local action, with its inputs."""
    required, optional = _input_lines(ctx.model.actions[key].inputs, 4)
    return code_block(
        block_id,
        title,
        [f"- uses: {ctx.action_reference(key)}"],
        LineGroup("  with:", required, optional),
    )


def permission_union(workflow: Workflow) -> str | dict[str, str] | None:
    """The permissions a caller must grant: the highest level of each scope the workflow declares.

    Returns:
        `write-all` or `read-all` when the workflow says so, a mapping of scope to level, an empty
        mapping when everything declared is `{}` or `none`, or None when nothing is declared.
    """
    declared = [
        source
        for source in (
            workflow.permissions,
            *(mapping(j).get("permissions") for j in workflow.jobs.values()),
        )
        if isinstance(source, str | Mapping)
    ]
    if not declared:
        return None
    if WRITE_ALL in declared:
        return WRITE_ALL
    levels: dict[str, str] = {}
    for source in declared:
        if source == READ_ALL:
            scopes = dict.fromkeys(_READ_ALL_SCOPES, "read")
        else:
            scopes = {k: v for k, v in mapping(source).items() if isinstance(v, str)}
        for scope, level in scopes.items():
            if _PERMISSION_RANK.get(level, 0) > _PERMISSION_RANK.get(levels.get(scope, "none"), 0):
                levels[scope] = level
    if READ_ALL in declared and all(level == "read" for level in levels.values()):
        return READ_ALL if set(levels) == set(_READ_ALL_SCOPES) else levels
    return levels


def permission_tags(permissions: Any) -> tuple[str, ...]:
    """Permissions as short texts: a keyword as written, `scope: level` pairs, or `none ({})`."""
    if permissions is None:
        return ()
    if isinstance(permissions, str):
        return (permissions,)
    if not permissions:
        return ("none ({})",)
    return tuple(f"{scope}: {level}" for scope, level in mapping(permissions).items())


def permission_lines(permissions: str | dict[str, str] | None, indent: int) -> list[str]:
    """The `permissions:` entry of a caller job, or no line when nothing is declared."""
    pad = " " * indent
    if permissions is None:
        return []
    if isinstance(permissions, str):
        return [f"{pad}permissions: {permissions}"]
    if not permissions:
        return [f"{pad}permissions: {{}}"]
    return [
        f"{pad}permissions:",
        *(f"{pad}  {scope}: {level}" for scope, level in permissions.items()),
    ]


def job_id_of(key: str) -> str:
    """A valid job id for a workflow key: letters, digits, `-` and `_`, starting with a letter."""
    cleaned = _JOB_ID_UNSAFE.sub("-", key).strip("-")
    return cleaned if re.match(r"[A-Za-z_]", cleaned) else f"_{cleaned}" if cleaned else "call"


def workflow_usage(ctx: SiteContext, block_id: str, key: str) -> CodeBlock:
    """The caller job of a reusable workflow, with its inputs and secrets."""
    workflow = ctx.model.workflows[key]
    call = mapping(mapping(workflow.on).get("workflow_call"))
    head = ["jobs:", f"  {job_id_of(key)}:", f"    uses: {ctx.workflow_reference(key)}"]
    head += permission_lines(permission_union(workflow), 4)
    required, optional = _input_lines(mapping(call.get("inputs")), 6)
    secrets_required, secrets_optional = _secret_lines(call)
    return code_block(
        block_id,
        "Caller job",
        head,
        LineGroup("    with:", required, optional),
        LineGroup("    secrets:", secrets_required, secrets_optional),
    )


def _secret_lines(call: dict[str, Any]) -> tuple[list[list[str]], list[list[str]]]:
    required: list[list[str]] = []
    optional: list[list[str]] = []
    for name, raw in mapping(call.get("secrets")).items():
        reference = "${{ secrets." + name.upper().replace("-", "_") + " }}"
        if is_required(mapping(raw)):
            required.append(entry_lines(name, reference, 6, note="required"))
        else:
            optional.append(entry_lines(name, reference, 6, commented=True))
    return required, optional
