"""Which uploads a download can take: the files each job handles and how jobs reach each other.

A download takes an upload only when it can run after it: the uploading job is one the downloading
job waits for (through `needs`, directly or not), or it is the same job and the download comes
later.

Whether it does take it is decided by these rules, in this order; the first that applies answers.
CERTAIN and UNCERTAIN are the two ways to say yes, UNCERTAIN meaning that it rests on a guess about
a value only known when the workflow runs.

1. `artifact-ids`: the upload that an id traces to is CERTAIN; nothing else is taken.
2. A download with neither `name` nor `pattern` takes everything: CERTAIN.
3. Names are read through job outputs (`${{ needs.<job>.outputs.<x> }}` is the text of that output),
   then each `${{ matrix.<k> }}` is replaced by the value of k in every combination of the job's
   matrix. A key whose values are not all literal, or too many combinations, is left as written.
   A `pattern` is neither traced nor expanded. A name written in a called workflow is read there,
   with its own matrix and `env`, before the caller sees it; what it leaves unresolved is never
   read against the caller, so it matches only as UNCERTAIN.
4. The same expression written on both sides is one artifact: CERTAIN when its value is the same
   for the whole run (always so inside one job), UNCERTAIN otherwise (see `_is_shared`). It does
   not cover globs.
5. Names without an expression match when equal, and a glob by its own rules: CERTAIN.
6. An expression stands for any text: a name or glob that some text could satisfy is UNCERTAIN,
   except that a `*` of the glob covering the expression is CERTAIN. A name that is only expressions
   matches nothing else.
7. An output of the uploading job that could not be followed may be any upload of that job:
   UNCERTAIN.
"""

import fnmatch
import itertools
import re
from collections.abc import Callable, Collection, Iterator, Mapping
from dataclasses import dataclass, field, replace
from enum import IntEnum
from typing import Any

from ._artifact_names import (
    has_expression,
    names_match,
    only_expressions,
    pattern_matches,
    same_expressions,
    spelling,
)
from ._names import (
    NEEDS_OUTPUT,
    Matrix,
    mapping,
    property_name,
    through_output,
    to_str,
)
from .model import Edge, Handoff, HandoffKind, Workflow, YamlMapping

_EXPRESSION = re.compile(r"\$\{\{(.*?)\}\}", re.DOTALL)
_STRING = re.compile(r"'[^']*'")
_REFERENCE = re.compile(r"(?<![\w.-])([a-z]+)\.([\w-]+)")
_CONTEXT = re.compile(
    r"(?<![\w.-])(?:github|needs|inputs|vars|env|matrix|steps|runner|job|jobs|secrets|strategy)\b"
)
_MAX_PAIRS = 64
_STEP_ARTIFACT_ID = re.compile(r"\$\{\{\s*steps\.([\w-]+)\.outputs\.artifact-id\s*\}\}", re.I)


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


Renamer = Callable[[str, str], list[str]]
"""Spells a name of a job of a nested workflow: the job id and the name in, the names out."""


def _keep(job_id: str, name: str) -> list[str]:
    """Leave a name as written."""
    return [name]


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
        rename: Renamer = _keep,
    ) -> None:
        """Add the uploads, the downloads or both of a nested scan, in its order.

        Args:
            other: The scan of a local action or a called workflow.
            kinds: The kinds of file to take.
            same_workflow: Whether the nested scan is a local action, whose `needs` references are
                those of this workflow. A called workflow has jobs of its own, so its downloads by
                output stay with it.
            rename: Spells the names of the files taken, a name giving several when its job
                has a matrix; a called workflow resolves the outputs, matrix and `env` of its own
                jobs here, before they could be read as those of the caller.
        """
        for item in other.files:
            if not isinstance(item, kinds):
                continue
            if isinstance(item, Download) and item.outputs and not same_workflow:
                continue
            if isinstance(item, Upload):
                taken: list[File] = [Upload(name) for name in rename(other.job, item.name)]
            elif item.name is not None:
                taken = [replace(item, name=name) for name in rename(other.job, item.name)]
            else:
                taken = [item]
            for each in taken:
                self.add_file(each)

    def take_rows(
        self,
        exits: list[Handoff],
        entries: list[Handoff],
        via: str | None,
        rename: Renamer = _keep,
        guessed: Collection[Handoff] = (),
    ) -> None:
        """Add the rows of a nested scan as this job's own, each once; `via` replaces theirs.

        `rename` spells the names of the run artifacts like `take_files` does, so a row keeps
        the name of the file it stands for. A row that was uncertain only because its name held
        an expression stops being so when the name is spelt out; one in `guessed`, uncertain
        because an uncertain match takes it, stays so.
        """
        for found, kept in ((exits, self.exits), (entries, self.entries)):
            for row in found:
                for name in rename(row.job, row.name):
                    cleared = (
                        row.uncertain
                        and row not in guessed
                        and name != row.name
                        and not has_expression(name)
                    )
                    moved = replace(
                        row, job=self.job, name=name, uncertain=row.uncertain and not cleared
                    )
                    if via is not None:
                        moved = replace(moved, via=via)
                    if moved not in kept:
                        kept.append(moved)


@dataclass(frozen=True, slots=True)
class _Side:
    """One name of a match: its job, as written, read through outputs, and spelt out."""

    job: str
    name: str
    read: str
    names: list[str]


class Match(IntEnum):
    """How sure it is that a download takes an upload; the larger, the surer."""

    NONE = 0
    UNCERTAIN = 1
    CERTAIN = 2


class Flow:
    """The edges, exits and entries of one workflow, from the scans of its jobs.

    Whether a download takes an upload depends on the order the jobs run in, so it answers from the
    `needs` of the workflow and the order of the steps of one job.
    """

    def __init__(self, workflow: Workflow, scans: Mapping[str, Scan]) -> None:
        self._workflow = workflow
        self._scans = scans
        self._direct = _direct_needs(workflow)
        self._before = {job_id: _ancestors(self._direct, job_id) for job_id in workflow.jobs}
        self._traced = _traced_outputs(workflow, scans)
        self._calls = {job_id for job_id, job in workflow.jobs.items() if "uses" in job}
        self._downloads = {job_id: scan.downloads for job_id, scan in scans.items()}
        self._matrices = {job_id: Matrix(job) for job_id, job in workflow.jobs.items()}
        self._matches: dict[tuple[Download, str, str, str], Match] = {}
        self._expansions: dict[tuple[str, str], list[str]] = {}

    def edges(self) -> list[Edge]:
        """Link each job to the jobs it waits for when it takes their artifacts or reads outputs.

        An artifact can come from any job the consumer waits for, directly or through others; only
        the outputs of the jobs it lists in `needs` are readable.
        """
        edges = []
        for job_id, job in self._workflow.jobs.items():
            direct = self._direct[job_id]
            for producer in sorted(self._before[job_id]):
                files, guessed = self._files_between(producer, job_id)
                values = (
                    _used_outputs(job, producer, self._workflow.jobs[producer])
                    if producer in direct
                    else []
                )
                if files or values:
                    edges.append(Edge(producer, job_id, tuple(files), tuple(values), guessed))
        return edges

    def exits(self) -> list[Handoff]:
        """Return what leaves the run: the rows of the jobs, minus the artifacts a job takes.

        An artifact only an uncertain match takes stays, flagged `uncertain`.
        """
        return [
            replace(row, uncertain=True) if taken is Match.UNCERTAIN else row
            for row, taken in self._exit_matches().items()
            if taken is not Match.CERTAIN
        ]

    def guessed_exits(self) -> set[Handoff]:
        """Return the exits an uncertain match takes, flagged as `exits` flags them."""
        return {
            replace(row, uncertain=True)
            for row, taken in self._exit_matches().items()
            if taken is Match.UNCERTAIN
        }

    def entries(self) -> list[Handoff]:
        """Return what enters the run, each row once."""
        return list(dict.fromkeys(row for scan in self._scans.values() for row in scan.entries))

    def _exit_matches(self) -> dict[Handoff, Match]:
        """Map each row a job sends out to how surely a download takes what it stands for."""
        found: dict[Handoff, Match] = {}
        for scan in self._scans.values():
            for row in scan.exits:
                is_artifact = row.kind == HandoffKind.RUN_ARTIFACT
                found.setdefault(row, self._taken(row.job, row.name) if is_artifact else Match.NONE)
        return found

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
        return max(
            (match for consumer in self._scans for match in self._takes(producer, name, consumer)),
            default=Match.NONE,
        )

    def _takes(self, producer: str, name: str, consumer: str) -> list[Match]:
        """Return how surely each download of `consumer` takes the artifact, when it can at all."""
        takes = []
        for download in self._runnable(producer, name, consumer):
            match = self._match(download, producer, consumer, name)
            if match is not Match.NONE:
                takes.append(match)
        return takes

    def _runnable(self, producer: str, name: str, consumer: str) -> list[Download]:
        """Return the downloads of `consumer` that can run after `producer` uploads `name`."""
        if consumer != producer:
            return self._downloads[consumer] if producer in self._before[consumer] else []
        files = list(self._scans[consumer].files)
        upload = Upload(name)
        later = files[files.index(upload) + 1 :] if upload in files else []
        return [item for item in later if isinstance(item, Download)]

    def _match(self, download: Download, producer: str, consumer: str, name: str) -> Match:
        """Tell how surely a download takes the artifact `name` uploaded by job `producer`."""
        key = (download, producer, consumer, name)
        if key not in self._matches:
            self._matches[key] = self._decide(download, producer, consumer, name)
        return self._matches[key]

    def _decide(self, download: Download, producer: str, consumer: str, name: str) -> Match:
        """Apply rules 1 to 7: the first that applies answers; of rules 4 to 6 the surest does."""
        if download.outputs is not None:
            traced = any(self._traced.get(ref) == (producer, name) for ref in download.outputs)
            return Match.CERTAIN if traced else Match.NONE
        if download.name is None and download.pattern is None:
            return Match.CERTAIN
        up = self._side(producer, name)
        if download.name is None:
            return max(_pattern_match(text, download.pattern or "") for text in up.names)
        down = self._side(consumer, download.name)
        if len(up.names) * len(down.names) > _MAX_PAIRS and any(
            has_expression(text) for text in (*up.names, *down.names)
        ):
            up, down = replace(up, names=[up.read]), replace(down, names=[down.read])
        best = self._same_expression_match(up, down)
        if best is not Match.CERTAIN:
            best = max(best, _name_match(up.names, down.names))
        if best is Match.NONE and self._is_unfollowed(download.name, down.read, producer):
            return Match.UNCERTAIN
        return best

    def _side(self, job_id: str, name: str) -> "_Side":
        """Read a name of a job. What a called workflow wrote was read there, so it stays as is."""
        if job_id in self._calls:
            return _Side(job_id, name, name, [name])
        read = through_output(self._workflow, name)
        return _Side(job_id, name, read, self._expand(job_id, read))

    def _same_expression_match(self, up: "_Side", down: "_Side") -> Match:
        """Rule 4: the surest answer for names that are the same expression on both sides.

        The raw names count too, since reading an output can turn two different expressions into
        one; a download named by an output of the uploading job is the same value as the upload.
        """
        spellings = {spelling(text) for text in down.names}
        found = [text for text in up.names if has_expression(text) and spelling(text) in spellings]
        if (
            (up.name, down.name) != (up.read, down.read)
            and has_expression(up.name)
            and same_expressions(up.name, down.name)
        ):
            found.append(up.name)
        followed = self._is_output_of(down.name, up.job)
        best = Match.NONE
        for text in found:
            best = max(best, Match.CERTAIN if followed else self._same_expression(text, up, down))
        return best

    def _same_expression(self, text: str, up: "_Side", down: "_Side") -> Match:
        """Rule 4: the same expression on both sides, CERTAIN when it holds for the whole run.

        In one job it is the same value whatever it is, bar a step that changes it in between.
        """
        if up.job == down.job:
            return Match.CERTAIN
        shared = all(
            self._is_shared(found.group(1), up.job, down.job)
            for found in _EXPRESSION.finditer(text)
        )
        return Match.CERTAIN if shared else Match.UNCERTAIN

    def _is_shared(self, expression: str, producer: str, consumer: str) -> bool:
        """Tell whether an expression has the same value in two jobs of the run.

        That holds for the context of the run, the outputs of jobs, the inputs, the variables, the
        `env` of the workflow when no job redefines it, and a matrix key defined in the same way in
        both jobs. Steps, runner, job-level `env` and anything else may differ, and so may an
        expression with no context reference to read, such as `toJSON(matrix)`.
        """
        text = _STRING.sub("", expression).lower()
        references = _REFERENCE.findall(text)
        if "[" in text or "hashfiles" in text or len(references) != len(_CONTEXT.findall(text)):
            return False
        nested = producer in self._calls or consumer in self._calls
        for context, key in references:
            if context == "vars" or (context in ("needs", "inputs") and not nested):
                continue
            if context == "github" and key != "job" and not key.startswith("action"):
                continue
            if nested:
                return False
            if context == "env" and self._is_workflow_env(key, producer, consumer):
                continue
            if context == "matrix" and self._matrices[producer].shares(
                key, self._matrices[consumer]
            ):
                continue
            return False
        return True

    def _is_workflow_env(self, key: str, producer: str, consumer: str) -> bool:
        """Tell whether `env.<key>` is set by the workflow and by neither of the two jobs."""
        declared = {str(name).lower() for name in self._workflow.env}
        redefined = {
            str(name).lower()
            for job_id in (producer, consumer)
            for name in mapping(self._workflow.jobs[job_id].get("env"))
        }
        return key in declared - redefined

    @staticmethod
    def _is_output_of(name: str, producer: str) -> bool:
        """Tell whether `name` is exactly an output of job `producer`."""
        found = NEEDS_OUTPUT.fullmatch(name.strip())
        return bool(found) and property_name(found, 1) == producer.lower()

    def _is_unfollowed(self, name: str, followed: str, producer: str) -> bool:
        """Rule 7: `name` is an output of `producer` whose value could not be read."""
        return self._is_output_of(name, producer) and only_expressions(followed)

    def _expand(self, job_id: str, name: str) -> list[str]:
        """Rule 3: the names `${{ matrix.<k> }}` stands for in a job; the name itself if unknown."""
        key = (job_id, name)
        if key not in self._expansions:
            self._expansions[key] = self._matrices[job_id].names(name)
        return self._expansions[key]


def _name_match(ups: list[str], downs: list[str]) -> Match:
    """Rules 5 and 6 for two lists of names: equal plain names, else names that could be equal.

    Plain names are compared as sets. A pair with an expression is only compared closely when the
    text before the first expression and after the last one can agree, which almost always settles
    it.
    """
    plain_ups = {text for text in ups if not has_expression(text)}
    plain_downs = {text for text in downs if not has_expression(text)}
    if plain_ups & plain_downs:
        return Match.CERTAIN
    vague_ups = [text for text in ups if text not in plain_ups]
    vague_downs = [text for text in downs if text not in plain_downs]
    pairs = itertools.chain(
        itertools.product(vague_ups, downs), itertools.product(plain_ups, vague_downs)
    )
    if any(_ends_agree(up, down) and names_match(up, down) for up, down in pairs):
        return Match.UNCERTAIN
    return Match.NONE


def _ends_agree(first: str, second: str) -> bool:
    """Tell whether two names can both start and end alike, whatever their expressions stand for."""
    starts = [text.partition("${{")[0] for text in (first, second)]
    ends = [text.rpartition("}}")[2] for text in (first, second)]
    return (starts[0].startswith(starts[1]) or starts[1].startswith(starts[0])) and (
        ends[0].endswith(ends[1]) or ends[1].endswith(ends[0])
    )


def _pattern_match(upload: str, pattern: str) -> Match:
    """Rules 5 and 6 for a glob: CERTAIN when it holds whatever each expression stands for."""
    if not pattern_matches(upload, pattern):
        return Match.NONE
    covered = all(
        fnmatch.fnmatchcase(_EXPRESSION.sub(fill, upload), pattern) for fill in ("", "\0")
    )
    return Match.CERTAIN if covered else Match.UNCERTAIN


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


def _direct_needs(workflow: Workflow) -> dict[str, set[str]]:
    """Return, for each job, the ids of the jobs it lists in `needs`; job ids ignore case."""
    by_lower: dict[str, list[str]] = {}
    for job_id in workflow.jobs:
        by_lower.setdefault(job_id.lower(), []).append(job_id)
    return {
        job_id: {found for name in _needs(job) for found in by_lower.get(name.lower(), [])}
        for job_id, job in workflow.jobs.items()
    }


def _ancestors(direct: Mapping[str, set[str]], job_id: str) -> set[str]:
    """Return the jobs `job_id` waits for, through `needs` of any depth, except itself."""
    found: set[str] = set()
    pending = [job_id]
    while pending:
        for need in direct[pending.pop()]:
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
