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
   then each `${{ matrix.<k> }}` is replaced by every literal value of k in the job's matrix.
   A key whose values are not all literal, or too many combinations, is left as written.
4. The same expression written on both sides is one artifact: CERTAIN when its value is the same
   for the whole run, UNCERTAIN otherwise (see `_is_shared`).
5. Names without an expression match when equal, and a glob by its own rules: CERTAIN.
6. An expression stands for any text: a name or glob that some text could satisfy is UNCERTAIN,
   except that a `*` of the glob covering the expression is CERTAIN. A name that is only expressions
   matches nothing else.
7. An output of the uploading job that could not be followed may be any upload of that job:
   UNCERTAIN.
8. Last resort: a download with a plain name or pattern that no upload it can follow matches takes
   the uploads named only by an expression: UNCERTAIN.
"""

import fnmatch
import itertools
import math
import re
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass, field, replace
from enum import IntEnum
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
_MATRIX_RESERVED = ("include", "exclude")
_EXPRESSION = re.compile(r"\$\{\{(.*?)\}\}", re.DOTALL)
_STRING = re.compile(r"'[^']*'")
_REFERENCE = re.compile(r"(?<![\w.-])([a-z]+)\.([\w-]+)")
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

    def take_rows(
        self,
        exits: list[Handoff],
        entries: list[Handoff],
        via: str | None,
        rename: Callable[[str], str] = str,
    ) -> None:
        """Add the rows of a nested scan as this job's own, each once; `via` replaces theirs.

        `rename` spells the names of the run artifacts like `take_files` does, so a row keeps
        the name of the file it stands for.
        """
        for found, kept in ((exits, self.exits), (entries, self.entries)):
            for row in found:
                name = rename(row.name) if row.kind == HandoffKind.RUN_ARTIFACT else row.name
                cleared = row.uncertain and name != row.name and not has_expression(name)
                moved = replace(
                    row, job=self.job, name=name, uncertain=row.uncertain and not cleared
                )
                if via is not None:
                    moved = replace(moved, via=via)
                if moved not in kept:
                    kept.append(moved)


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
        self._before = {job_id: _ancestors(workflow, job_id) for job_id in workflow.jobs}
        self._traced = _traced_outputs(workflow, scans)
        self._orphans: set[tuple[str, Download]] | None = None
        self._matrices = {job_id: _matrix_values(job) for job_id, job in workflow.jobs.items()}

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
        return max(
            (match for consumer in self._scans for match in self._takes(producer, name, consumer)),
            default=Match.NONE,
        )

    def _takes(self, producer: str, name: str, consumer: str) -> list[Match]:
        """Return how surely each download of `consumer` takes the artifact, when it can at all."""
        takes = []
        for download in self._runnable(producer, name, consumer):
            match = self._match(download, producer, consumer, name)
            if match is Match.NONE and self._is_orphan(consumer, download):
                match = self._last_resort(download, producer, consumer, name)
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
                    and self._match(download, producer, consumer, name) is not Match.NONE
                ):
                    return True
        return False

    def _last_resort(self, download: Download, producer: str, consumer: str, name: str) -> Match:
        """Rule 8: a plain-named download meets an upload that is only expressions."""
        wanted = download.name if download.name is not None else download.pattern
        if download.outputs is not None or wanted is None or has_expression(wanted):
            return Match.NONE
        opaque = any(only_expressions(text) for text in self._expand(producer, name))
        return Match.UNCERTAIN if opaque else Match.NONE

    def _match(self, download: Download, producer: str, consumer: str, name: str) -> Match:
        """Tell how surely a download takes the artifact `name` uploaded by job `producer`."""
        if download.outputs is not None:
            traced = any(self._traced.get(ref) == (producer, name) for ref in download.outputs)
            return Match.CERTAIN if traced else Match.NONE
        if download.name is None and download.pattern is None:
            return Match.CERTAIN
        upload = through_output(self._workflow, name)
        ups = self._expand(producer, upload)
        if download.name is None:
            return max(_pattern_match(text, download.pattern or "") for text in ups)
        wanted = through_output(self._workflow, download.name)
        best = Match.NONE
        for left, right in ((name, download.name), (upload, wanted)):
            if has_expression(left) and same_expressions(left, right):
                traced = left is upload and self._is_output_of(download.name, producer)
                best = max(
                    best,
                    Match.CERTAIN if traced else self._same_expression(left, producer, consumer),
                )
        downs = self._expand(consumer, wanted)
        best = max(best, _name_match(ups, downs))
        if best is Match.NONE and self._is_unfollowed(download.name, wanted, producer):
            return Match.UNCERTAIN
        return best

    def _same_expression(self, text: str, producer: str, consumer: str) -> Match:
        """Rule 4: the same expression on both sides, CERTAIN when it holds for the whole run."""
        shared = all(
            self._is_shared(found.group(1), producer, consumer)
            for found in _EXPRESSION.finditer(text)
        )
        return Match.CERTAIN if shared else Match.UNCERTAIN

    def _is_shared(self, expression: str, producer: str, consumer: str) -> bool:
        """Tell whether an expression has the same value in two jobs of the run.

        That holds for the context of the run, the outputs of jobs, the inputs, the variables, the
        `env` of the workflow when no job redefines it, and a matrix key with the same literal
        values in both jobs. Steps, runner, job-level `env` and anything else may differ.
        """
        text = _STRING.sub("", expression).lower()
        if "[" in text or "hashfiles" in text:
            return False
        for context, key in _REFERENCE.findall(text):
            if context in ("needs", "inputs", "vars"):
                continue
            if context == "github" and key != "job" and not key.startswith("action"):
                continue
            if context == "env" and self._is_workflow_env(key, producer, consumer):
                continue
            values = self._matrices[producer].get(key)
            if (
                context == "matrix"
                and values is not None
                and values == self._matrices[consumer].get(key)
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
            for name in _mapping(self._workflow.jobs[job_id].get("env"))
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
        keys = sorted({property_name(found, 1) for found in _MATRIX.finditer(name)})
        matrix = self._matrices[job_id]
        lists = [matrix.get(key) for key in keys]
        if not keys or any(values is None for values in lists):
            return [name]
        if math.prod(len(values or []) for values in lists) > _MAX_MATRIX_NAMES:
            return [name]
        names = []
        for row in itertools.product(*lists):
            chosen = dict(zip(keys, row, strict=True))
            if not any(_is_excluded(chosen, entry) for entry in matrix.excluded):
                names.append(_fill_matrix(name, chosen))
        return names or [name]


def _name_match(ups: list[str], downs: list[str]) -> Match:
    """Rules 5 and 6 for two lists of names: equal plain names, else names that could be equal."""
    plain = {text for text in ups if not has_expression(text)}
    if plain & {text for text in downs if not has_expression(text)}:
        return Match.CERTAIN
    vague = any(
        names_match(up, down)
        for up in ups
        for down in downs
        if has_expression(up) or has_expression(down)
    )
    return Match.UNCERTAIN if vague else Match.NONE


def _pattern_match(upload: str, pattern: str) -> Match:
    """Rules 5 and 6 for a glob: CERTAIN when it holds whatever each expression stands for."""
    if not pattern_matches(upload, pattern):
        return Match.NONE
    if has_expression(pattern):
        return Match.UNCERTAIN
    covered = all(
        fnmatch.fnmatchcase(_EXPRESSION.sub(fill, upload), pattern) for fill in ("", "\0", "\0\0")
    )
    return Match.CERTAIN if covered else Match.UNCERTAIN


class _Matrix(dict[str, list[str] | None]):
    """The literal values of each key of a job's matrix, lower-cased; None when not all literal."""

    excluded: list[Mapping[str, str]]

    def __init__(self) -> None:
        super().__init__()
        self.excluded = []


def _matrix_values(job: YamlMapping) -> _Matrix:
    """Read the matrix of a job: its keys, `include` values and literal `exclude` entries.

    A value that is an expression or not text, or an `include` that is an expression, makes the
    keys it could touch unknown, and so does a matrix that is itself an expression.
    """
    strategy = job.get("strategy")
    matrix = strategy.get("matrix") if isinstance(strategy, dict) else None
    found = _Matrix()
    if not isinstance(matrix, dict):
        return found
    include = matrix.get("include")
    unknown_include = include is not None and not isinstance(include, list)
    rows = [{key: item} for key, item in matrix.items() if str(key).lower() not in _MATRIX_RESERVED]
    rows += [row for row in include if isinstance(row, dict)] if isinstance(include, list) else []
    for row in rows:
        for key, item in row.items():
            name = str(key).lower()
            for each in item if isinstance(item, list) else [item]:
                known = found.get(name, [])
                if known is None:
                    continue
                if _is_literal(each):
                    text = to_str(each)
                    found[name] = known if text in known else [*known, text]
                else:
                    found[name] = None
    if unknown_include:
        for name in found:
            found[name] = None
    exclude = matrix.get("exclude")
    if isinstance(exclude, list):
        found.excluded = [
            {str(key).lower(): to_str(value) for key, value in entry.items()}
            for entry in exclude
            if isinstance(entry, dict) and all(_is_literal(value) for value in entry.values())
        ]
    return found


def _is_literal(value: Any) -> bool:
    """Tell whether a matrix value is plain text, a number, a boolean or null."""
    if isinstance(value, str):
        return not has_expression(value)
    return value is None or isinstance(value, bool | int | float)


def _is_excluded(chosen: Mapping[str, str], entry: Mapping[str, str]) -> bool:
    """Tell whether an `exclude` entry rules out a combination, judging only the keys it shares."""
    shared = entry.keys() & chosen.keys()
    return (
        bool(shared)
        and entry.keys() <= chosen.keys()
        and all(entry[k] == chosen[k] for k in shared)
    )


def _fill_matrix(name: str, row: Mapping[str, str]) -> str:
    """Replace each `${{ matrix.x }}` of a name by the value the row gives x."""
    return _MATRIX.sub(lambda found: row[property_name(found, 1)], name)


def _mapping(value: Any) -> Mapping[Any, Any]:
    """Return the value if it is a mapping, else an empty one."""
    return value if isinstance(value, dict) else {}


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
        for output, text in _mapping(job.get("outputs")).items():
            if (job_id.lower(), str(output).lower()) == wanted and isinstance(text, str):
                return text.strip() or name
    return name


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
