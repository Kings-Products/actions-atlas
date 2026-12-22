"""How the jobs of a workflow hand work over: edges between jobs, and what enters or leaves the run.

Uploads and rule matches found inside local composite actions and inside local reusable workflows
are attributed to the job that calls them. `${{ inputs.x }}` in those is resolved against the
caller's `with`, then the input default; at the top level of a workflow it is left as written.
"""

import fnmatch
import re
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field, replace
from typing import Any

from ._references import Reference, RefKind, Resolver
from ._rules import Rule
from .model import (
    Action,
    Edge,
    Handoff,
    HandoffKind,
    Handoffs,
    Role,
    Workflow,
    YamlMapping,
)

UPLOAD_ARTIFACT = "actions/upload-artifact"
DOWNLOAD_ARTIFACT = "actions/download-artifact"
DEFAULT_ARTIFACT_NAME = "artifact"
STEP = "step"

_INPUT_EXPRESSION = re.compile(r"\$\{\{\s*inputs\.([\w-]+)\s*\}\}")

Context = Mapping[str, str] | None
"""Values of the inputs in scope, by lower-case name; None at the top level of a workflow."""
_Stack = tuple[Reference, ...]


@dataclass(frozen=True, slots=True)
class _Download:
    """A `download-artifact` step: one artifact by name, or those matching a pattern."""

    name: str | None
    pattern: str | None

    def covers(self, artifact: str) -> bool:
        """Tell whether the step downloads an artifact; with neither field it takes them all."""
        if self.name is not None:
            return self.name == artifact
        return self.pattern is None or fnmatch.fnmatchcase(artifact, self.pattern)


@dataclass(slots=True)
class _Scan:
    """What one job uploads, downloads, sends out of the run and takes into it, in step order."""

    job: str
    uploads: list[str] = field(default_factory=list)
    downloads: list[_Download] = field(default_factory=list)
    exits: list[Handoff] = field(default_factory=list)
    entries: list[Handoff] = field(default_factory=list)


@dataclass(frozen=True, slots=True)
class _Step:
    """A step with what the rules need to know about its `uses`."""

    body: YamlMapping
    given: YamlMapping
    """The step's `with` inputs."""
    local: str | None
    """Key of the local action the step uses."""
    external: str | None
    """Lower-case `owner/repo[/path]` of an external action, without `@ref`."""


class Engine:
    """Computes the handoffs of the workflows of one repository."""

    def __init__(
        self,
        actions: Mapping[str, Action],
        workflows: Mapping[str, Workflow],
        resolver: Resolver,
        rules: tuple[Rule, ...],
    ) -> None:
        """Create an engine.

        Args:
            actions: The local actions by key.
            workflows: The local workflows by key.
            resolver: Resolves a `uses` value to a local action or workflow.
            rules: The rules that mark steps as sending files out or bringing them in.
        """
        self._actions = actions
        self._workflows = workflows
        self._resolver = resolver
        self._rules = rules
        self._memo: dict[tuple[str, tuple[tuple[str, str], ...] | None], dict[str, _Scan]] = {}

    def handoffs(self, key: str) -> Handoffs:
        """Return the edges, exits and entries of the workflow with this key."""
        scans = self._scan_workflow(key, None, ())
        exits, entries = _leaving(scans)
        return Handoffs(edges=_edges(self._workflows[key], scans), exits=exits, entries=entries)

    def _scan_workflow(self, key: str, context: Context, stack: _Stack) -> dict[str, _Scan]:
        """Scan every job of a workflow; the result depends only on the key and the inputs."""
        memo_key = (key, None if context is None else tuple(sorted(context.items())))
        if memo_key not in self._memo:
            self._memo[memo_key] = {
                job_id: self._scan_job(job_id, job, context, stack)
                for job_id, job in self._workflows[key].jobs.items()
            }
        return self._memo[memo_key]

    def _scan_job(self, job_id: str, job: YamlMapping, context: Context, stack: _Stack) -> _Scan:
        """Scan the workflow a job calls, if any, then the job's own steps."""
        scan = _Scan(job_id)
        target = self._resolver.resolve(job.get("uses"))
        if target and target.kind is RefKind.WORKFLOW and target not in stack:
            self._scan_called_workflow(target, job, context, (*stack, target), scan)
        self._scan_steps(job.get("steps"), context, None, stack, scan)
        return scan

    def _scan_called_workflow(
        self, target: Reference, job: YamlMapping, context: Context, stack: _Stack, scan: _Scan
    ) -> None:
        """Attribute what a called workflow sends and takes to the job that calls it."""
        called = self._workflows[target.key]
        inputs = input_context(_workflow_inputs(called), job.get("with"), context)
        inner = self._scan_workflow(target.key, inputs, stack)
        for nested in inner.values():
            scan.uploads += nested.uploads
            scan.downloads += nested.downloads
        exits, entries = _leaving(inner)
        via = f"workflow {target.key}"
        scan.exits += [replace(row, job=scan.job, via=via) for row in exits]
        scan.entries += [replace(row, job=scan.job, via=via) for row in entries]

    def _scan_steps(
        self, steps: Any, context: Context, via: str | None, stack: _Stack, scan: _Scan
    ) -> None:
        """Scan a list of steps; `via` names the local action that holds them, if any."""
        for raw in steps if isinstance(steps, list) else []:
            if isinstance(raw, dict):
                step = self._describe(raw)
                where = via or STEP
                _record_artifact(step, context, where, scan)
                self._record_rule_matches(step, context, where, scan)
                self._scan_local_action(step, context, stack, scan)

    def _describe(self, body: YamlMapping) -> _Step:
        """Tell what a step uses: a local action, an external one, or neither."""
        uses = body.get("uses")
        target = self._resolver.resolve(uses)
        given = body.get("with")
        return _Step(
            body=body,
            given=given if isinstance(given, dict) else {},
            local=target.key if target and target.kind is RefKind.ACTION else None,
            external=uses.partition("@")[0].lower()
            if isinstance(uses, str) and not target
            else None,
        )

    def _record_rule_matches(self, step: _Step, context: Context, where: str, scan: _Scan) -> None:
        """Add a row for each rule the step matches."""
        for rule in self._rules:
            if _matches(rule, step, context):
                via = step.local if rule.action else where
                row = Handoff(scan.job, rule.kind, rule.name, via)
                (scan.exits if rule.role is Role.EXIT else scan.entries).append(row)

    def _scan_local_action(self, step: _Step, context: Context, stack: _Stack, scan: _Scan) -> None:
        """Scan the steps of the local composite action a step uses, unless that would recurse."""
        if step.local not in self._actions:
            return
        reference = Reference(RefKind.ACTION, step.local)
        if reference in stack:
            return
        action = self._actions[step.local]
        inputs = input_context(action.inputs, step.given, context)
        self._scan_steps(action.runs.get("steps"), inputs, step.local, (*stack, reference), scan)


def to_str(value: Any) -> str:
    """Spell a YAML scalar the way GitHub expressions do: no value is empty, booleans lower-case."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


def resolve_inputs(text: str, context: Context) -> str:
    """Replace `${{ inputs.x }}` with the value in scope; unknown inputs stay as written."""
    if context is None:
        return text
    return _INPUT_EXPRESSION.sub(lambda m: context.get(m.group(1).lower(), m.group(0)), text)


def input_context(specs: Any, given: Any, parent: Context) -> dict[str, str]:
    """Return the value of every declared input: what the caller passed, else its default, else "".

    Args:
        specs: The declared inputs of the action or workflow.
        given: The caller's `with` mapping.
        parent: The inputs in scope in the caller, to resolve expressions in `given`.
    """
    given = given if isinstance(given, dict) else {}
    context: dict[str, str] = {}
    for name, spec in (specs if isinstance(specs, dict) else {}).items():
        if name in given:
            value = resolve_inputs(to_str(given[name]), parent)
        elif isinstance(spec, dict) and "default" in spec:
            value = to_str(spec["default"])
        else:
            value = ""
        context[name.lower()] = value
    return context


def iter_strings(value: Any) -> Iterator[str]:
    """Yield every string found anywhere inside nested mappings and lists."""
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for item in value.values():
            yield from iter_strings(item)
    elif isinstance(value, list):
        for item in value:
            yield from iter_strings(item)


def _record_artifact(step: _Step, context: Context, where: str, scan: _Scan) -> None:
    """Note what an upload or download step does with run artifacts."""
    if step.external == UPLOAD_ARTIFACT:
        name = resolve_inputs(to_str(step.given.get("name", DEFAULT_ARTIFACT_NAME)), context)
        # An input the caller left unset empties the name: the step is guarded by it and does
        # not run.
        if name:
            scan.uploads.append(name)
            condition = step.body.get("if")
            scan.exits.append(
                Handoff(
                    scan.job,
                    HandoffKind.RUN_ARTIFACT,
                    name,
                    where,
                    None if condition is None else to_str(condition),
                )
            )
    elif step.external == DOWNLOAD_ARTIFACT:
        name, pattern = step.given.get("name"), step.given.get("pattern")
        scan.downloads.append(
            _Download(
                None if name is None else resolve_inputs(to_str(name), context),
                None if pattern is None else resolve_inputs(to_str(pattern), context),
            )
        )


def _matches(rule: Rule, step: _Step, context: Context) -> bool:
    """Tell whether a rule applies to a step, including its required `with` input."""
    if rule.action:
        found = step.local == rule.action
    elif rule.uses:
        found = step.external == rule.uses.lower()
    else:
        script = step.body.get("run")
        found = isinstance(script, str) and rule.run in script
    if found and rule.input:
        found = resolve_inputs(to_str(step.given.get(rule.input)), context) != ""
    return found


def _is_consumed(artifact: str, downloads: list[_Download]) -> bool:
    """Tell whether any download step takes the artifact."""
    return any(download.covers(artifact) for download in downloads)


def _leaving(scans: Mapping[str, _Scan]) -> tuple[list[Handoff], list[Handoff]]:
    """Return the exits and entries of a whole workflow; an artifact a job downloads is no exit."""
    downloads = [download for scan in scans.values() for download in scan.downloads]
    exits: list[Handoff] = []
    entries: list[Handoff] = []
    for scan in scans.values():
        for row in scan.exits:
            consumed = row.kind == HandoffKind.RUN_ARTIFACT and _is_consumed(row.name, downloads)
            if not consumed and row not in exits:
                exits.append(row)
        entries += [row for row in scan.entries if row not in entries]
    return exits, entries


def _edges(workflow: Workflow, scans: Mapping[str, _Scan]) -> list[Edge]:
    """Link each job to the jobs it `needs` when it downloads their artifacts or reads outputs."""
    edges = []
    for job_id, job in workflow.jobs.items():
        for need in _needs(job):
            if need not in scans:
                continue
            files = sorted(
                {
                    name
                    for name in scans[need].uploads
                    if _is_consumed(name, scans[job_id].downloads)
                }
            )
            values = _used_outputs(job, need)
            if files or values:
                edges.append(Edge(need, job_id, tuple(files), tuple(values)))
    return edges


def _needs(job: YamlMapping) -> list[str]:
    """Return the sorted `needs` of a job, given as one name or a list."""
    needs = job.get("needs")
    return sorted([needs] if isinstance(needs, str) else (needs or []))


def _workflow_inputs(workflow: Workflow) -> Any:
    """Return the inputs a reusable workflow declares under `on.workflow_call`."""
    call = workflow.on.get("workflow_call") if isinstance(workflow.on, dict) else None
    return call.get("inputs") if isinstance(call, dict) else None


def _used_outputs(job: YamlMapping, need: str) -> list[str]:
    """Return the sorted names of the outputs of job `need` that appear anywhere in `job`."""
    name = re.escape(need)
    pattern = re.compile(
        rf"needs(?:\.{name}|\[\s*['\"]{name}['\"]\s*\])\.outputs"
        r"(?:\.([\w-]+)|\[\s*['\"]([\w-]+)['\"]\s*\])"
    )
    found = {
        match.group(1) or match.group(2)
        for text in iter_strings(job)
        for match in pattern.finditer(text)
    }
    return sorted(found)
