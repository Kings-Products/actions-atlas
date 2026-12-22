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
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field, replace
from typing import Any

from ._artifact_names import has_expression, names_match, pattern_matches
from ._references import Reference, Resolver
from ._rules import Rule
from .model import (
    Action,
    ActionType,
    Edge,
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

# Names inside `${{ }}` are case-insensitive, like the properties of every context.
_PROPERTY = r"(?:\.([\w-]+)|\[\s*['\"]([\w-]+)['\"]\s*\])"
_INPUT_EXPRESSION = re.compile(rf"\$\{{\{{\s*inputs{_PROPERTY}\s*\}}\}}", re.I)
_NEEDS_OUTPUT = re.compile(rf"\$\{{\{{\s*needs{_PROPERTY}\.outputs{_PROPERTY}\s*\}}\}}", re.I)
_STEP_ARTIFACT_ID = re.compile(r"\$\{\{\s*steps\.([\w-]+)\.outputs\.artifact-id\s*\}\}", re.I)
_THIS_RUN = re.compile(r"\$\{\{\s*github\.run_id\s*\}\}", re.I)
_THIS_REPOSITORY = re.compile(r"\$\{\{\s*github\.repository\s*\}\}", re.I)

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
class _Upload:
    """An artifact a step uploads."""

    name: str


@dataclass(frozen=True, slots=True)
class _Download:
    """A `download-artifact` step of this run: one artifact by name, by pattern or by output."""

    name: str | None
    pattern: str | None
    outputs: tuple[tuple[str, str], ...] | None = None
    """For `artifact-ids`: the `(job, output)` pairs it reads, lower-cased; empty when none can be
    traced. None when the step does not use `artifact-ids`."""


_File = _Upload | _Download


@dataclass(slots=True)
class _Scan:
    """What one job uploads, downloads, sends out of the run and takes into it, in step order."""

    job: str
    files: dict[_File, None] = field(default_factory=dict)
    """The uploads and downloads in the order steps reach them, each once. An upload keeps its first
    place and a download its last, which is what decides whether a download can follow an upload."""
    upload_ids: dict[str, str] = field(default_factory=dict)
    """Artifact name by lower-cased `id` of the job's own upload steps."""
    exits: list[Handoff] = field(default_factory=list)
    entries: list[Handoff] = field(default_factory=list)

    @property
    def uploads(self) -> list[str]:
        """The names of the artifacts the job uploads."""
        return [item.name for item in self.files if isinstance(item, _Upload)]

    @property
    def downloads(self) -> list[_Download]:
        """The downloads of the job."""
        return [item for item in self.files if isinstance(item, _Download)]

    def add_file(self, item: _File) -> None:
        """Note an upload or a download, each once.

        Keeping repeats out stops nested actions that each use the next one twice from growing the
        lists exponentially.
        """
        if isinstance(item, _Download):
            self.files.pop(item, None)
        self.files.setdefault(item)

    def take_files(self, other: "_Scan", kinds: tuple[type, ...], same_workflow: bool) -> None:
        """Add the uploads, the downloads or both of a nested scan, in its order.

        Args:
            other: The scan of a local action or a called workflow.
            kinds: The kinds of file to take.
            same_workflow: Whether the nested scan is a local action, whose `needs` references are
                those of this workflow. A called workflow has jobs of its own, so its downloads by
                output stay with it.
        """
        for item in other.files:
            if not isinstance(item, kinds):
                continue
            if isinstance(item, _Download) and item.outputs and not same_workflow:
                continue
            self.add_file(item)

    def take_rows(self, exits: list[Handoff], entries: list[Handoff], via: str | None) -> None:
        """Add the rows of a nested scan as this job's own, each once; `via` replaces theirs."""
        for found, kept in ((exits, self.exits), (entries, self.entries)):
            for row in found:
                moved = (
                    replace(row, job=self.job)
                    if via is None
                    else replace(row, job=self.job, via=via)
                )
                if moved not in kept:
                    kept.append(moved)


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
        self._memo: dict[tuple[str, tuple[tuple[str, str], ...] | None], dict[str, _Scan]] = {}
        self._action_memo: dict[tuple[str, tuple[tuple[str, str], ...]], _Scan] = {}

    def handoffs(self, key: str) -> Handoffs:
        """Return the edges, exits and entries of the workflow with this key.

        Raises:
            ScanError: Something unexpected went wrong; its `key` names the workflow to blame.
        """
        scans = self._scan_workflow(key, None, (Reference(RefKind.WORKFLOW, key),))
        try:
            flow = _Flow(self._workflows[key], scans)
            return Handoffs(edges=flow.edges(), exits=flow.exits(), entries=flow.entries())
        except Exception as error:
            raise ScanError(key, error) from error

    def _scan_workflow(self, key: str, context: Context, stack: _Stack) -> dict[str, _Scan]:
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
        # Downloads first: a job of the called workflow cannot take what a sibling job of it uploads
        # unless it waits for it, and the flow of the called workflow has already settled that.
        for kind in (_Download, _Upload):
            for nested in inner.values():
                scan.take_files(nested, (kind,), same_workflow=False)
        flow = _Flow(called, inner)
        scan.take_rows(flow.exits(), flow.entries(), f"workflow {target.key}")

    def _scan_steps(
        self, steps: Any, context: Context, via: str | None, stack: _Stack, scan: _Scan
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

    def _record_artifact(self, step: _Step, context: Context, where: str, scan: _Scan) -> None:
        """Note what an upload, a download or a merge step does with run artifacts."""
        if step.external == UPLOAD_ARTIFACT:
            name = _given(step, "name", context) or ""
            # An input the caller left unset empties the name: the step is guarded by it and does
            # not run. A step with no `name` at all uploads the default one.
            if "name" not in step.given:
                name = DEFAULT_ARTIFACT_NAME
            _record_upload(step, name, where, scan)
        elif step.external == MERGE_ARTIFACTS:
            scan.add_file(_Download(None, _given(step, "pattern", context) or ANY_ARTIFACT))
            name = _given(step, "name", context) or DEFAULT_MERGED_NAME
            _record_upload(step, name, where, scan)
        elif step.external == DOWNLOAD_ARTIFACT:
            if self._reads_another_run(step, context):
                scan.entries.append(_foreign_entry(step, context, where, scan.job))
            else:
                scan.add_file(_download(step, context))

    def _reads_another_run(self, step: _Step, context: Context) -> bool:
        """Tell whether a download takes artifacts from another run or repository.

        The action reads `run-id` and `repository` only when it gets a `github-token`; without one
        it takes the current run's artifacts whatever they say.
        """
        if not _given(step, "github-token", context):
            return False
        run_id = _given(step, "run-id", context) or ""
        repository = _given(step, "repository", context) or ""
        other_run = bool(run_id) and not _THIS_RUN.fullmatch(run_id)
        own = self._repository is not None and repository.lower() == self._repository.lower()
        other_repository = (
            bool(repository) and not _THIS_REPOSITORY.fullmatch(repository) and not own
        )
        return other_run or other_repository

    def _record_rule_matches(self, step: _Step, context: Context, where: str, scan: _Scan) -> None:
        """Add a row for each rule the step matches."""
        for rule in self._rules:
            if _matches(rule, step, context):
                via = step.local if rule.action else where
                row = Handoff(scan.job, rule.kind, rule.name, via)
                (scan.exits if rule.role is Role.EXIT else scan.entries).append(row)

    def _scan_local_action(self, step: _Step, context: Context, stack: _Stack, scan: _Scan) -> None:
        """Scan the steps of the local composite action a step uses, unless that would recurse."""
        action = self._actions.get(step.local) if step.local else None
        if action is None or action.type is not ActionType.COMPOSITE:
            return
        reference = Reference(RefKind.ACTION, step.local or "")
        if reference in stack:
            return
        inputs = input_context(action.inputs, step.given, context)
        inner = self._scan_action(reference.key, inputs, (*stack, reference))
        scan.take_files(inner, (_Upload, _Download), same_workflow=True)
        scan.take_rows(inner.exits, inner.entries, None)

    def _scan_action(self, key: str, inputs: Mapping[str, str], stack: _Stack) -> _Scan:
        """Scan a composite action's steps once per set of inputs; the rows carry no job."""
        memo_key = (key, tuple(sorted(inputs.items())))
        if memo_key not in self._action_memo:
            scan = _Scan("")
            self._scan_steps(self._actions[key].runs.get("steps"), inputs, key, stack, scan)
            self._action_memo[memo_key] = scan
        return self._action_memo[memo_key]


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
    return _INPUT_EXPRESSION.sub(
        lambda found: context.get((found.group(1) or found.group(2)).lower(), found.group(0)), text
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


def _given(step: _Step, name: str, context: Context) -> str | None:
    """Return a `with` input as resolved text, or None when it is not set or empty."""
    if name not in step.given:
        return None
    return resolve_inputs(to_str(step.given[name]), context).strip() or None


def _record_upload(step: _Step, name: str, where: str, scan: _Scan) -> None:
    """Note an uploaded artifact: the file, the step id that can name it, and its exit."""
    if not name:
        return
    scan.add_file(_Upload(name))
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


def _download(step: _Step, context: Context) -> _Download:
    """Describe a download of this run by its inputs; `artifact-ids` is followed to job outputs."""
    ids = _given(step, "artifact-ids", context)
    if ids is not None:
        return _Download(None, None, _traced_ids(ids))
    return _Download(_given(step, "name", context), _given(step, "pattern", context))


def _traced_ids(ids: str) -> tuple[tuple[str, str], ...]:
    """Return the `(job, output)` pairs of the `needs.<job>.outputs.<x>` items of an id list.

    An id that is a number or any other expression cannot be followed and is left out.
    """
    pairs = []
    for item in ids.split(","):
        found = _NEEDS_OUTPUT.fullmatch(item.strip())
        if found:
            pairs.append(
                (
                    (found.group(1) or found.group(2)).lower(),
                    (found.group(3) or found.group(4)).lower(),
                )
            )
    return tuple(pairs)


def _foreign_entry(step: _Step, context: Context, where: str, job: str) -> Handoff:
    """Return the entry for a download that brings in artifacts of another run.

    It is a guess when the run is only known at run time: an expression such as a step output may
    well be the current run. A literal run id, or a literal other repository, is certain.
    """
    label = next(
        (
            text
            for text in (_given(step, key, context) for key in ("name", "pattern", "artifact-ids"))
            if text
        ),
        ANY_ARTIFACT,
    )
    condition = step.body.get("if")
    repository = _given(step, "repository", context) or ""
    elsewhere = bool(repository) and not has_expression(repository)
    run_id = _given(step, "run-id", context) or ""
    return Handoff(
        job,
        HandoffKind.RUN_ARTIFACT,
        label,
        where,
        None if condition is None else to_str(condition),
        uncertain=not elsewhere and (has_expression(run_id) or has_expression(repository)),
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


class _Flow:
    """The edges, exits and entries of one workflow, from the scans of its jobs.

    Whether a download takes an upload depends on the order the jobs run in, so it answers from the
    `needs` of the workflow and the order of the steps of one job.
    """

    def __init__(self, workflow: Workflow, scans: Mapping[str, _Scan]) -> None:
        self._workflow = workflow
        self._scans = scans
        self._before = {job_id: _ancestors(workflow, job_id) for job_id in workflow.jobs}
        self._traced = _traced_outputs(workflow, scans)

    def edges(self) -> list[Edge]:
        """Link each job to the jobs it waits for when it takes their artifacts or reads outputs.

        An artifact can come from any job the consumer waits for, directly or through others; only
        the outputs of the jobs it lists in `needs` are readable.
        """
        edges = []
        for job_id, job in self._workflow.jobs.items():
            direct = _direct_needs(self._workflow, job_id)
            for producer in sorted(self._before[job_id]):
                files, guessed = self._files_between(producer, job_id)
                values = _used_outputs(job, producer, self._workflow.jobs[producer])
                if producer not in direct:
                    values = []
                if files or values:
                    edges.append(Edge(producer, job_id, tuple(files), tuple(values), guessed))
        return edges

    def exits(self) -> list[Handoff]:
        """Return what leaves the run: the rows of the jobs, without the artifacts a job takes."""
        found: dict[Handoff, None] = {}
        for scan in self._scans.values():
            for row in scan.exits:
                if row.kind != HandoffKind.RUN_ARTIFACT or not self._is_taken(row.job, row.name):
                    found.setdefault(row)
        return list(found)

    def entries(self) -> list[Handoff]:
        """Return what enters the run, each row once."""
        return list(dict.fromkeys(row for scan in self._scans.values() for row in scan.entries))

    def _files_between(self, producer: str, consumer: str) -> tuple[list[str], bool]:
        """Return the artifacts of `producer` the consumer downloads, and whether one is a guess."""
        files = []
        guessed = False
        for name in dict.fromkeys(self._scans[producer].uploads):
            takers = self._takers(producer, name, consumer)
            if takers:
                files.append(name)
                guessed = guessed or all(_is_guess(name, taker) for taker in takers)
        return sorted(files), guessed

    def _is_taken(self, producer: str, name: str) -> bool:
        """Tell whether any download of the workflow can take the artifact a job uploads."""
        return any(self._takers(producer, name, consumer) for consumer in self._scans)

    def _takers(self, producer: str, name: str, consumer: str) -> list[_Download]:
        """Return the downloads of `consumer` that can run after `producer` uploads `name`."""
        files = list(self._scans[consumer].files)
        if consumer == producer:
            upload = _Upload(name)
            files = files[files.index(upload) + 1 :] if upload in files else []
        elif producer not in self._before[consumer]:
            return []
        return [
            item
            for item in files
            if isinstance(item, _Download) and self._takes(item, producer, name)
        ]

    def _takes(self, download: _Download, producer: str, name: str) -> bool:
        """Tell whether a download can take the artifact `name` uploaded by job `producer`."""
        if download.outputs is not None:
            return any(self._traced.get(ref) == (producer, name) for ref in download.outputs)
        if download.name is not None:
            return names_match(name, self._through_output(download.name))
        return download.pattern is None or pattern_matches(name, download.pattern)

    def _through_output(self, name: str) -> str:
        """Replace a name that is `${{ needs.<job>.outputs.<x> }}` by what that job output holds.

        A job that publishes the name of its artifact as an output usually writes the same
        expression in both places, which is the only way to tell two such names apart.
        """
        found = _NEEDS_OUTPUT.fullmatch(name.strip())
        if not found:
            return name
        wanted = (
            (found.group(1) or found.group(2)).lower(),
            (found.group(3) or found.group(4)).lower(),
        )
        for job_id, job in self._workflow.jobs.items():
            outputs = job.get("outputs")
            for output, text in (outputs if isinstance(outputs, dict) else {}).items():
                if (job_id.lower(), str(output).lower()) == wanted and isinstance(text, str):
                    return text.strip() or name
        return name


def _is_guess(name: str, download: _Download) -> bool:
    """Tell whether a download took an artifact only because an expression stands for any text."""
    if download.outputs is not None:
        return False
    if download.name is not None:
        return has_expression(name) or has_expression(download.name)
    return download.pattern is not None and (
        has_expression(name) or has_expression(download.pattern)
    )


def _traced_outputs(
    workflow: Workflow, scans: Mapping[str, _Scan]
) -> dict[tuple[str, str], tuple[str, str]]:
    """Map `(job, output)`, lower-cased, to the job and artifact name that output carries.

    Only the plain case is followed: an output that is exactly the `artifact-id` output of an upload
    step with an `id`, in the job that declares the output.
    """
    traced = {}
    for job_id, job in workflow.jobs.items():
        outputs = job.get("outputs")
        for output, text in (outputs if isinstance(outputs, dict) else {}).items():
            found = _STEP_ARTIFACT_ID.fullmatch(to_str(text).strip())
            name = scans[job_id].upload_ids.get(found.group(1).lower()) if found else None
            if name:
                traced[(job_id.lower(), str(output).lower())] = (job_id, name)
    return traced


def _direct_needs(workflow: Workflow, job_id: str) -> set[str]:
    """Return the ids of the jobs `job_id` lists in `needs`, matched without regard to case."""
    return _job_ids(workflow, _needs(workflow.jobs[job_id]))


def _job_ids(workflow: Workflow, names: list[str]) -> set[str]:
    """Return the jobs of the workflow that the names point at; job ids are case-insensitive."""
    by_lower: dict[str, list[str]] = {}
    for job_id in workflow.jobs:
        by_lower.setdefault(job_id.lower(), []).append(job_id)
    return {job_id for name in names for job_id in by_lower.get(name.lower(), [])}


def _ancestors(workflow: Workflow, job_id: str) -> set[str]:
    """Return the jobs `job_id` waits for, through `needs` of any depth, except itself."""
    found: set[str] = set()
    pending = [job_id]
    while pending:
        for need in _direct_needs(workflow, pending.pop()):
            if need not in found:
                found.add(need)
                pending.append(need)
    found.discard(job_id)
    return found


def _needs(job: YamlMapping) -> list[str]:
    """Return the sorted `needs` of a job, given as one name or a list; other items are ignored."""
    needs = job.get("needs")
    if isinstance(needs, str):
        return [needs]
    if isinstance(needs, list):
        return sorted({item for item in needs if isinstance(item, str)})
    return []


def _workflow_inputs(workflow: Workflow) -> Any:
    """Return the inputs a reusable workflow declares under `on.workflow_call`."""
    call = workflow.on.get("workflow_call") if isinstance(workflow.on, dict) else None
    return call.get("inputs") if isinstance(call, dict) else None


def _used_outputs(job: YamlMapping, need: str, producer: YamlMapping) -> list[str]:
    """Return the sorted names of the outputs of job `need` that appear anywhere in `job`.

    Job ids and output names are matched without regard to case; an output the producer declares is
    spelt as declared.
    """
    name = re.escape(need)
    pattern = re.compile(
        rf"needs(?:\.{name}|\[\s*['\"]{name}['\"]\s*\])\.outputs"
        r"(?:\.([\w-]+)|\[\s*['\"]([\w-]+)['\"]\s*\])",
        re.I,
    )
    declared = producer.get("outputs")
    spelling = (
        {str(key).lower(): str(key) for key in declared} if isinstance(declared, dict) else {}
    )
    found: dict[str, str] = {}
    for text in iter_strings(job):
        for match in pattern.finditer(text):
            written = match.group(1) or match.group(2)
            found.setdefault(written.lower(), spelling.get(written.lower(), written))
    return sorted(found.values())
