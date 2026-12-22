"""How the jobs of a workflow hand work over: edges between jobs, and what enters or leaves the run.

Uploads and rule matches found inside local composite actions and inside local reusable workflows
are attributed to the job that calls them. `${{ inputs.x }}` in those is resolved against the
caller's `with`, then the input default; at the top level of a workflow it is left as written.

A download takes an artifact only when it can run after the upload: the uploading job is one the
downloading job waits for (through `needs`, directly or not), or it is the same job and the download
comes later. A download that reads another run, repository or token scope takes none of this run's
artifacts and is an entry instead.
"""

import re
from collections.abc import Mapping
from dataclasses import dataclass, replace
from enum import Enum
from typing import Any

from ._artifact_names import has_expression
from ._flow import Download, Flow, Scan, Upload
from ._names import (
    NEEDS_OUTPUT,
    PROPERTY,
    make_opaque,
    property_name,
    readable,
    scope_names,
    to_str,
)
from ._references import Reference, Resolver
from ._rules import Rule
from .model import (
    Action,
    ActionType,
    Handoff,
    HandoffKind,
    Handoffs,
    RefKind,
    Role,
    Workflow,
    YamlMapping,
)

UPLOAD_ARTIFACT = "actions/upload-artifact"
DOWNLOAD_ARTIFACT = "actions/download-artifact"
MERGE_ARTIFACTS = "actions/upload-artifact/merge"
DEFAULT_ARTIFACT_NAME = "artifact"
DEFAULT_MERGED_NAME = "merged-artifacts"
ANY_ARTIFACT = "*"
STEP = "step"

_INPUT_EXPRESSION = re.compile(rf"\$\{{\{{\s*inputs{PROPERTY}\s*\}}\}}", re.I)
_THIS_RUN = re.compile(r"\$\{\{\s*github\.run_id\s*\}\}", re.I)
_TRIGGERING_RUN = re.compile(r"\$\{\{\s*github\.event\.workflow_run\.id\s*\}\}", re.I)
_THIS_REPOSITORY = re.compile(r"\$\{\{\s*github\.repository\s*\}\}", re.I)


class Source(Enum):
    """Which run a download reads."""

    THIS_RUN = "this run"
    OTHER_RUN = "another run or repository"
    UNKNOWN = "decided at run time"


Context = Mapping[str, str] | None
"""Values of the inputs in scope, by lower-case name; None at the top level of a workflow."""
_Stack = tuple[Reference, ...]


class ScanError(Exception):
    """Reading the handoffs of a workflow failed in a way nobody planned for."""

    def __init__(self, key: str, error: Exception) -> None:
        """Create the error.

        Args:
            key: The workflow whose own jobs or steps were being read; for a called workflow, the
                called one, not the caller.
            error: What was raised.
        """
        super().__init__(f"unexpected {type(error).__name__}: {error}")
        self.key = key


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
        repository: str | None,
    ) -> None:
        """Create an engine.

        Args:
            actions: The local actions by key.
            workflows: The local workflows by key.
            resolver: Resolves a `uses` value to a local action or workflow.
            rules: The rules that mark steps as sending files out or bringing them in.
            repository: `owner/name` of the repository being read, if known; a download from
                another repository reads another run.
        """
        self._actions = actions
        self._workflows = workflows
        self._resolver = resolver
        self._rules = rules
        self._repository = repository
        self._memo: dict[tuple[str, tuple[tuple[str, str], ...] | None], dict[str, Scan]] = {}
        self._action_memo: dict[tuple[str, tuple[tuple[str, str], ...]], Scan] = {}

    def handoffs(self, key: str) -> Handoffs:
        """Return the edges, exits and entries of the workflow with this key.

        Raises:
            ScanError: Something unexpected went wrong; its `key` names the workflow to blame.
        """
        scans = self._scan_workflow(key, None, (Reference(RefKind.WORKFLOW, key),))
        try:
            flow = Flow(self._workflows[key], scans)
            return _readable(Handoffs(flow.edges(), flow.exits(), flow.entries()))
        except Exception as error:
            raise ScanError(key, error) from error

    def _scan_workflow(self, key: str, context: Context, stack: _Stack) -> dict[str, Scan]:
        """Scan every job of a workflow; the result depends only on the key and the inputs."""
        memo_key = (key, None if context is None else tuple(sorted(context.items())))
        if memo_key not in self._memo:
            try:
                self._memo[memo_key] = {
                    job_id: self._scan_job(job_id, job, context, stack)
                    for job_id, job in self._workflows[key].jobs.items()
                }
            except ScanError:
                raise
            except Exception as error:
                raise ScanError(key, error) from error
        return self._memo[memo_key]

    def _scan_job(self, job_id: str, job: YamlMapping, context: Context, stack: _Stack) -> Scan:
        """Scan the workflow a job calls, if any, then the job's own steps."""
        scan = Scan(job_id)
        target = self._resolver.resolve(job.get("uses"))
        if target and target.kind is RefKind.WORKFLOW and target not in stack:
            self._scan_called_workflow(target, job, context, (*stack, target), scan)
        self._scan_steps(job.get("steps"), context, None, stack, scan)
        return scan

    def _scan_called_workflow(
        self, target: Reference, job: YamlMapping, context: Context, stack: _Stack, scan: Scan
    ) -> None:
        """Attribute what a called workflow sends and takes to the job that calls it."""
        called = self._workflows[target.key]
        given = input_context(_workflow_inputs(called), job.get("with"), context)
        # A text the called workflow could misread (its own matrix or `env` meeting a reference of
        # the caller's) goes in only after the names are read, so it stays `${{ inputs.x }}` there.
        inputs = {
            name: f"${{{{ inputs.{name} }}}}" if _misreadable(text) else text
            for name, text in given.items()
        }
        inner = self._scan_workflow(target.key, inputs, stack)

        def rename(job_id: str, name: str) -> list[str]:
            return [
                resolve_inputs(make_opaque(text), given)
                for text in scope_names(called, job_id, name)
            ]

        # Downloads first: a job of the called workflow cannot take what a sibling job of it uploads
        # unless it waits for it, and the flow of the called workflow has already settled that.
        for kind in (Download, Upload):
            for nested in inner.values():
                scan.take_files(nested, (kind,), same_workflow=False, rename=rename)
        flow = Flow(called, inner)
        scan.take_rows(
            flow.exits(), flow.entries(), f"workflow {target.key}", rename, flow.guessed_exits()
        )

    def _scan_steps(
        self, steps: Any, context: Context, via: str | None, stack: _Stack, scan: Scan
    ) -> None:
        """Scan a list of steps; `via` names the local action that holds them, if any."""
        for raw in steps if isinstance(steps, list) else []:
            if isinstance(raw, dict):
                step = self._describe(raw)
                where = via or STEP
                self._record_artifact(step, context, where, scan)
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

    def _record_artifact(self, step: _Step, context: Context, where: str, scan: Scan) -> None:
        """Note what an upload, a download or a merge step does with run artifacts."""
        if step.external == UPLOAD_ARTIFACT:
            name = _given(step, "name", context) or ""
            # An input the caller left unset empties the name: the step is guarded by it and does
            # not run. A step with no `name` at all uploads the default one.
            if "name" not in step.given:
                name = DEFAULT_ARTIFACT_NAME
            _record_upload(step, name, where, scan)
        elif step.external == MERGE_ARTIFACTS:
            scan.add_file(Download(None, _given(step, "pattern", context) or ANY_ARTIFACT))
            name = _given(step, "name", context) or DEFAULT_MERGED_NAME
            _record_upload(step, name, where, scan)
        elif step.external == DOWNLOAD_ARTIFACT:
            source = self._download_source(step, context)
            if source is Source.THIS_RUN:
                scan.add_file(_download(step, context))
            else:
                scan.entries.append(
                    _foreign_entry(step, context, where, scan.job, source is Source.UNKNOWN)
                )

    def _download_source(self, step: _Step, context: Context) -> Source:
        """Tell which run a download reads: this one, another one, or one only known at run time.

        The action reads `run-id` and `repository` only when it gets a `github-token`; without one
        it takes the current run's artifacts whatever they say. A literal run id, the run that
        triggered this one, or a literal other repository is certainly elsewhere; any other
        expression may well be this run.
        """
        if not _given(step, "github-token", context):
            return Source.THIS_RUN
        run_id = _given(step, "run-id", context) or ""
        repository = _given(step, "repository", context) or ""
        own = self._repository is not None and repository.lower() == self._repository.lower()
        if repository and not has_expression(repository) and not own:
            return Source.OTHER_RUN
        if run_id and (not has_expression(run_id) or _TRIGGERING_RUN.fullmatch(run_id)):
            return Source.OTHER_RUN
        unknown = (run_id and not _THIS_RUN.fullmatch(run_id)) or (
            repository and not own and not _THIS_REPOSITORY.fullmatch(repository)
        )
        return Source.UNKNOWN if unknown else Source.THIS_RUN

    def _record_rule_matches(self, step: _Step, context: Context, where: str, scan: Scan) -> None:
        """Add a row for each rule the step matches."""
        for rule in self._rules:
            if _matches(rule, step, context):
                via = step.local if rule.action else where
                row = Handoff(scan.job, rule.kind, rule.name, via)
                (scan.exits if rule.role is Role.EXIT else scan.entries).append(row)

    def _scan_local_action(self, step: _Step, context: Context, stack: _Stack, scan: Scan) -> None:
        """Scan the steps of the local composite action a step uses, unless that would recurse."""
        action = self._actions.get(step.local) if step.local else None
        if action is None or action.type is not ActionType.COMPOSITE:
            return
        reference = Reference(RefKind.ACTION, step.local or "")
        if reference in stack:
            return
        inputs = input_context(action.inputs, step.given, context)
        inner = self._scan_action(reference.key, inputs, (*stack, reference))
        scan.take_files(inner, (Upload, Download), same_workflow=True)
        scan.take_rows(inner.exits, inner.entries, None)

    def _scan_action(self, key: str, inputs: Mapping[str, str], stack: _Stack) -> Scan:
        """Scan a composite action's steps once per set of inputs; the rows carry no job."""
        memo_key = (key, tuple(sorted(inputs.items())))
        if memo_key not in self._action_memo:
            scan = Scan("")
            self._scan_steps(self._actions[key].runs.get("steps"), inputs, key, stack, scan)
            self._action_memo[memo_key] = scan
        return self._action_memo[memo_key]


def _misreadable(text: str) -> bool:
    """Tell whether a caller's text holds a reference that means something else in the callee."""
    return make_opaque(text) != text or bool(_INPUT_EXPRESSION.search(text))


def _readable(found: Handoffs) -> Handoffs:
    """Drop the marks that kept a called workflow's own expressions out of the caller's reach."""
    return Handoffs(
        edges=[replace(edge, files=tuple(map(readable, edge.files))) for edge in found.edges],
        exits=[replace(row, name=readable(row.name)) for row in found.exits],
        entries=[replace(row, name=readable(row.name)) for row in found.entries],
    )


def resolve_inputs(text: str, context: Context) -> str:
    """Replace `${{ inputs.x }}` with the value in scope; unknown inputs stay as written."""
    if context is None:
        return text
    return _INPUT_EXPRESSION.sub(
        lambda found: context.get(property_name(found, 1), found.group(0)), text
    )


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


def _given(step: _Step, name: str, context: Context) -> str | None:
    """Return a `with` input as resolved text, or None when it is not set or empty."""
    if name not in step.given:
        return None
    return resolve_inputs(to_str(step.given[name]), context).strip() or None


def _record_upload(step: _Step, name: str, where: str, scan: Scan) -> None:
    """Note an uploaded artifact: the file, the step id that can name it, and its exit."""
    if not name:
        return
    scan.add_file(Upload(name))
    step_id = step.body.get("id")
    if isinstance(step_id, str):
        scan.upload_ids.setdefault(step_id.lower(), name)
    condition = step.body.get("if")
    scan.exits.append(
        Handoff(
            scan.job,
            HandoffKind.RUN_ARTIFACT,
            name,
            where,
            None if condition is None else to_str(condition),
            uncertain=has_expression(name),
        )
    )


def _download(step: _Step, context: Context) -> Download:
    """Describe a download of this run by its inputs; `artifact-ids` is followed to job outputs."""
    ids = _given(step, "artifact-ids", context)
    if ids is not None:
        return Download(None, None, _traced_ids(ids))
    return Download(_given(step, "name", context), _given(step, "pattern", context))


def _traced_ids(ids: str) -> tuple[tuple[str, str], ...]:
    """Return the `(job, output)` pairs of the `needs.<job>.outputs.<x>` items of an id list.

    An id that is a number or any other expression cannot be followed and is left out.
    """
    pairs = []
    for item in ids.split(","):
        found = NEEDS_OUTPUT.fullmatch(item.strip())
        if found:
            pairs.append((property_name(found, 1), property_name(found, 3)))
    return tuple(pairs)


def _foreign_entry(step: _Step, context: Context, where: str, job: str, uncertain: bool) -> Handoff:
    """Return the entry for a download that brings in artifacts of another run."""
    label = next(
        (
            text
            for text in (_given(step, key, context) for key in ("name", "pattern", "artifact-ids"))
            if text
        ),
        ANY_ARTIFACT,
    )
    condition = step.body.get("if")
    return Handoff(
        job,
        HandoffKind.RUN_ARTIFACT,
        label,
        where,
        None if condition is None else to_str(condition),
        uncertain=uncertain,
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


def _workflow_inputs(workflow: Workflow) -> Any:
    """Return the inputs a reusable workflow declares under `on.workflow_call`."""
    call = workflow.on.get("workflow_call") if isinstance(workflow.on, dict) else None
    return call.get("inputs") if isinstance(call, dict) else None
