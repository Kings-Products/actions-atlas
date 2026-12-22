"""Which uploads a download can take: the files each job handles and how jobs reach each other.

A download takes an artifact only when it can run after the upload: the uploading job is one the
downloading job waits for (through `needs`, directly or not), or it is the same job and the download
comes later.
"""

import itertools
import re
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass, field, replace
from enum import Enum
from typing import Any

from ._artifact_names import (
    has_expression,
    names_match,
    only_expressions,
    pattern_matches,
    same_expressions,
)
from .model import Edge, Handoff, HandoffKind, Workflow, YamlMapping

# Names inside `${{ }}` are case-insensitive, like the properties of every context.
PROPERTY = r"(?:\.([\w-]+)|\[\s*['\"]([\w-]+)['\"]\s*\])"
NEEDS_OUTPUT = re.compile(rf"\$\{{\{{\s*needs{PROPERTY}\.outputs{PROPERTY}\s*\}}\}}", re.I)
_MATRIX = re.compile(rf"\$\{{\{{\s*matrix{PROPERTY}\s*\}}\}}", re.I)
_MAX_MATRIX_NAMES = 64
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

    def take_files(
        self,
        other: "Scan",
        kinds: tuple[type, ...],
        same_workflow: bool,
        rename: Callable[[str], str] = str,
    ) -> None:
        """Add the uploads, the downloads or both of a nested scan, in its order.

        Args:
            other: The scan of a local action or a called workflow.
            kinds: The kinds of file to take.
            same_workflow: Whether the nested scan is a local action, whose `needs` references are
                those of this workflow. A called workflow has jobs of its own, so its downloads by
                output stay with it.
            rename: Spells the names of the files taken; a called workflow resolves the `needs`
                of its own jobs here, before they could be read as those of the caller.
        """
        for item in other.files:
            if not isinstance(item, kinds):
                continue
            if isinstance(item, Download) and item.outputs and not same_workflow:
                continue
            if isinstance(item, Upload):
                item = Upload(rename(item.name))
            elif item.name is not None:
                item = replace(item, name=rename(item.name))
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


class Match(Enum):
    """How sure it is that a download takes an upload."""

    NONE = "no"
    UNCERTAIN = "an expression stands for any text"
    CERTAIN = "yes"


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
        self._orphans: set[tuple[str, Download]] | None = None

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
        """Return what leaves the run: the rows of the jobs, minus the artifacts a job takes.

        An artifact only an uncertain match takes stays, flagged `uncertain`.
        """
        found: dict[Handoff, None] = {}
        for scan in self._scans.values():
            for row in scan.exits:
                taken = (
                    self._taken(row.job, row.name)
                    if row.kind == HandoffKind.RUN_ARTIFACT
                    else Match.NONE
                )
                if taken is Match.NONE:
                    found.setdefault(row)
                elif taken is Match.UNCERTAIN:
                    found.setdefault(replace(row, uncertain=True))
        return list(found)

    def entries(self) -> list[Handoff]:
        """Return what enters the run, each row once."""
        return list(dict.fromkeys(row for scan in self._scans.values() for row in scan.entries))

    def _files_between(self, producer: str, consumer: str) -> tuple[list[str], bool]:
        """Return the artifacts of `producer` the consumer downloads, and whether one is a guess."""
        files = []
        guessed = False
        for name in dict.fromkeys(self._scans[producer].uploads):
            takes = self._takes(producer, name, consumer)
            if takes:
                files.append(name)
                guessed = guessed or Match.CERTAIN not in takes
        return sorted(files), guessed

    def _taken(self, producer: str, name: str) -> Match:
        """Tell how surely any download of the workflow takes the artifact a job uploads."""
        found = {
            match for consumer in self._scans for match in self._takes(producer, name, consumer)
        }
        if Match.CERTAIN in found:
            return Match.CERTAIN
        return Match.UNCERTAIN if found else Match.NONE

    def _takes(self, producer: str, name: str, consumer: str) -> list[Match]:
        """Return how surely each download of `consumer` takes the artifact, when it can at all.

        A download that takes nothing anywhere, and whose name is plain text, is also given the
        uploads named only by an expression: they may well be it. That is the last resort, so a
        download that has a better match never gets one.
        """
        takes = []
        for download in self._runnable(producer, name, consumer):
            match = self._match(download, producer, name)
            if match is Match.NONE and self._is_orphan(consumer, download):
                match = self._last_resort(download, producer, name)
            if match is not Match.NONE:
                takes.append(match)
        return takes

    def _runnable(self, producer: str, name: str, consumer: str) -> list[Download]:
        """Return the downloads of `consumer` that can run after `producer` uploads `name`."""
        files = list(self._scans[consumer].files)
        if consumer == producer:
            upload = Upload(name)
            files = files[files.index(upload) + 1 :] if upload in files else []
        elif producer not in self._before[consumer]:
            return []
        return [item for item in files if isinstance(item, Download)]

    def _is_orphan(self, consumer: str, download: Download) -> bool:
        """Tell whether a download matches no upload it can follow, even an uncertain one."""
        if self._orphans is None:
            self._orphans = {
                (consumer, download)
                for consumer, scan in self._scans.items()
                for download in scan.downloads
                if not self._has_match(consumer, download)
            }
        return (consumer, download) in self._orphans

    def _has_match(self, consumer: str, download: Download) -> bool:
        """Tell whether some upload the download can follow matches it, without the last resort."""
        for producer in (*self._before[consumer], consumer):
            for name in dict.fromkeys(self._scans[producer].uploads):
                if (
                    download in self._runnable(producer, name, consumer)
                    and self._match(download, producer, name) is not Match.NONE
                ):
                    return True
        return False

    def _last_resort(self, download: Download, producer: str, name: str) -> Match:
        """Return UNCERTAIN when a plain-named download meets an upload that is only expressions."""
        wanted = download.name if download.name is not None else download.pattern
        if download.outputs is not None or wanted is None or has_expression(wanted):
            return Match.NONE
        opaque = any(only_expressions(text) for text in self._upload_names(producer, name))
        return Match.UNCERTAIN if opaque else Match.NONE

    def _match(self, download: Download, producer: str, name: str) -> Match:
        """Tell how surely a download takes the artifact `name` uploaded by job `producer`."""
        if download.outputs is not None:
            traced = any(self._traced.get(ref) == (producer, name) for ref in download.outputs)
            return Match.CERTAIN if traced else Match.NONE
        best = Match.NONE
        for upload in self._upload_names(producer, name):
            if download.name is not None:
                found = self._name_match(upload, download.name, producer)
            elif download.pattern is None:
                found = Match.CERTAIN
            elif pattern_matches(upload, download.pattern):
                plain = not (has_expression(upload) or has_expression(download.pattern))
                everything = not download.pattern.strip("*")
                found = Match.CERTAIN if plain or everything else Match.UNCERTAIN
            else:
                found = Match.NONE
            if found is Match.CERTAIN:
                return found
            if found is Match.UNCERTAIN:
                best = found
        return best

    def _name_match(self, upload: str, download: str, producer: str) -> Match:
        """Compare an uploaded name with the `name` of a download, following job outputs.

        The same expression on both sides is the same artifact, whatever it holds. A name that is
        an output of the uploading job but cannot be followed, as when the job calls a workflow or
        a local action that sets it, may be that upload: an uncertain match.
        """
        if has_expression(upload) and same_expressions(upload, download):
            return Match.CERTAIN
        known = (through_output(self._workflow, upload), through_output(self._workflow, download))
        if has_expression(known[0]) and same_expressions(*known):
            return Match.CERTAIN
        if names_match(*known):
            plain = not (has_expression(known[0]) or has_expression(known[1]))
            return Match.CERTAIN if plain else Match.UNCERTAIN
        if self._is_unfollowed_output(download, known[1], producer):
            return Match.UNCERTAIN
        return Match.NONE

    def _is_unfollowed_output(self, name: str, followed: str, producer: str) -> bool:
        """Tell whether `name` is an output of `producer` whose value could not be read."""
        found = NEEDS_OUTPUT.fullmatch(name.strip())
        return (
            bool(found) and property_name(found, 1) == producer.lower() and has_expression(followed)
        )

    def _upload_names(self, producer: str, name: str) -> list[str]:
        """Return the names an upload can have: `${{ matrix.x }}` takes every literal value of x."""
        keys = {property_name(found, 1) for found in _MATRIX.finditer(name)}
        values = _matrix_values(self._workflow.jobs[producer])
        if not keys or not keys <= values.keys():
            return [name]
        ordered = sorted(keys)
        combos = list(itertools.product(*(values[key] for key in ordered)))
        if len(combos) > _MAX_MATRIX_NAMES:
            return [name]
        return [_fill_matrix(name, dict(zip(ordered, row, strict=True))) for row in combos]


def _fill_matrix(name: str, row: Mapping[str, str]) -> str:
    """Replace each `${{ matrix.x }}` of a name by the value the row gives x."""
    return _MATRIX.sub(lambda found: row[property_name(found, 1)], name)


def through_output(workflow: Workflow, name: str) -> str:
    """Replace a name that is `${{ needs.<job>.outputs.<x> }}` by what that job output holds.

    A job that publishes the name of its artifact as an output usually writes the same expression
    in both places, which is the only way to tell two such names apart. A name that cannot be
    followed is returned as written.
    """
    found = NEEDS_OUTPUT.fullmatch(name.strip())
    if not found:
        return name
    wanted = (property_name(found, 1), property_name(found, 3))
    for job_id, job in workflow.jobs.items():
        outputs = job.get("outputs")
        for output, text in (outputs if isinstance(outputs, dict) else {}).items():
            if (job_id.lower(), str(output).lower()) == wanted and isinstance(text, str):
                return text.strip() or name
    return name


def _matrix_values(job: YamlMapping) -> dict[str, list[str]]:
    """Return the literal values of each key of the job's matrix, lower-cased, `include` too."""
    strategy = job.get("strategy")
    matrix = strategy.get("matrix") if isinstance(strategy, dict) else None
    values: dict[str, list[str]] = {}
    if not isinstance(matrix, dict):
        return values
    extra = matrix.get("include")
    rows = [{key: item} for key, item in matrix.items() if isinstance(item, list)]
    rows += [row for row in extra if isinstance(row, dict)] if isinstance(extra, list) else []
    for row in rows:
        for key, item in row.items():
            if str(key).lower() in ("include", "exclude"):
                continue
            for each in item if isinstance(item, list) else [item]:
                if isinstance(each, str | int | float | bool) or each is None:
                    text = to_str(each)
                    known = values.setdefault(str(key).lower(), [])
                    if text not in known:
                        known.append(text)
    return values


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
