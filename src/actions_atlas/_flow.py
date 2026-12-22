"""Which uploads a download can take: the files each job handles and how jobs reach each other.

A download takes an artifact only when it can run after the upload: the uploading job is one the
downloading job waits for (through `needs`, directly or not), or it is the same job and the download
comes later.
"""

import re
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field, replace
from typing import Any

from ._artifact_names import has_expression, names_match, pattern_matches
from .model import Edge, Handoff, HandoffKind, Workflow, YamlMapping

# Names inside `${{ }}` are case-insensitive, like the properties of every context.
PROPERTY = r"(?:\.([\w-]+)|\[\s*['\"]([\w-]+)['\"]\s*\])"
NEEDS_OUTPUT = re.compile(rf"\$\{{\{{\s*needs{PROPERTY}\.outputs{PROPERTY}\s*\}}\}}", re.I)
_STEP_ARTIFACT_ID = re.compile(r"\$\{\{\s*steps\.([\w-]+)\.outputs\.artifact-id\s*\}\}", re.I)


def property_name(found: re.Match[str], first_group: int) -> str:
    """Return the lower-cased name of a `PROPERTY` match that starts at `first_group`."""
    return (found.group(first_group) or found.group(first_group + 1)).lower()


def to_str(value: Any) -> str:
    """Spell a YAML scalar the way GitHub expressions do: no value is empty, booleans lower-case."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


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


@dataclass(frozen=True, slots=True)
class Upload:
    """An artifact a step uploads."""

    name: str


@dataclass(frozen=True, slots=True)
class Download:
    """A `download-artifact` step of this run: one artifact by name, by pattern or by output."""

    name: str | None
    pattern: str | None
    outputs: tuple[tuple[str, str], ...] | None = None
    """For `artifact-ids`: the `(job, output)` pairs it reads, lower-cased; empty when none can be
    traced. None when the step does not use `artifact-ids`."""


File = Upload | Download


@dataclass(slots=True)
class Scan:
    """What one job uploads, downloads, sends out of the run and takes into it, in step order."""

    job: str
    files: dict[File, None] = field(default_factory=dict)
    """The uploads and downloads in the order steps reach them, each once. An upload keeps its first
    place and a download its last, which is what decides whether a download can follow an upload."""
    upload_ids: dict[str, str] = field(default_factory=dict)
    """Artifact name by lower-cased `id` of the job's own upload steps."""
    exits: list[Handoff] = field(default_factory=list)
    entries: list[Handoff] = field(default_factory=list)

    @property
    def uploads(self) -> list[str]:
        """The names of the artifacts the job uploads."""
        return [item.name for item in self.files if isinstance(item, Upload)]

    @property
    def downloads(self) -> list[Download]:
        """The downloads of the job."""
        return [item for item in self.files if isinstance(item, Download)]

    def add_file(self, item: File) -> None:
        """Note an upload or a download, each once.

        Keeping repeats out stops nested actions that each use the next one twice from growing the
        lists exponentially.
        """
        if isinstance(item, Download):
            self.files.pop(item, None)
        self.files.setdefault(item)

    def take_files(self, other: "Scan", kinds: tuple[type, ...], same_workflow: bool) -> None:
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
            if isinstance(item, Download) and item.outputs and not same_workflow:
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


class Flow:
    """The edges, exits and entries of one workflow, from the scans of its jobs.

    Whether a download takes an upload depends on the order the jobs run in, so it answers from the
    `needs` of the workflow and the order of the steps of one job.
    """

    def __init__(self, workflow: Workflow, scans: Mapping[str, Scan]) -> None:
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

    def _takers(self, producer: str, name: str, consumer: str) -> list[Download]:
        """Return the downloads of `consumer` that can run after `producer` uploads `name`."""
        files = list(self._scans[consumer].files)
        if consumer == producer:
            upload = Upload(name)
            files = files[files.index(upload) + 1 :] if upload in files else []
        elif producer not in self._before[consumer]:
            return []
        return [
            item
            for item in files
            if isinstance(item, Download) and self._takes(item, producer, name)
        ]

    def _takes(self, download: Download, producer: str, name: str) -> bool:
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
        found = NEEDS_OUTPUT.fullmatch(name.strip())
        if not found:
            return name
        wanted = (property_name(found, 1), property_name(found, 3))
        for job_id, job in self._workflow.jobs.items():
            outputs = job.get("outputs")
            for output, text in (outputs if isinstance(outputs, dict) else {}).items():
                if (job_id.lower(), str(output).lower()) == wanted and isinstance(text, str):
                    return text.strip() or name
        return name


def _is_guess(name: str, download: Download) -> bool:
    """Tell whether a download took an artifact only because an expression stands for any text."""
    if download.outputs is not None:
        return False
    if download.name is not None:
        return has_expression(name) or has_expression(download.name)
    return download.pattern is not None and (
        has_expression(name) or has_expression(download.pattern)
    )


def _traced_outputs(
    workflow: Workflow, scans: Mapping[str, Scan]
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
