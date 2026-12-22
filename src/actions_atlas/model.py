"""Typed model of a read repository.

Everything the reader derives is a dataclass or an enum. Raw YAML content that is passed through
untouched (jobs, steps, inputs as written in the file) stays in plain mappings, aliased as
`YamlMapping`. `Model.to_dict` gives the JSON-ready form: plain strings, numbers, lists and
mappings that are copies, so the result can be dumped by any serialiser and changed freely.
"""

from copy import deepcopy
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any, TypeAlias

YamlMapping: TypeAlias = dict[str, Any]
"""A mapping read from YAML and kept as written, with string keys."""


class RunnerOs(StrEnum):
    """Operating system a job runs on, inferred from its `runs-on` labels."""

    LINUX = "linux"
    WINDOWS = "windows"
    MACOS = "macos"
    EXPRESSION = "expression"
    """The label is a `${{ }}` expression, so the system is only known at run time."""
    NONE = "none"
    """The job runs no machine of its own: it calls a reusable workflow or declares no runner."""
    UNKNOWN = "unknown"
    """A label that names no known system, such as a self-hosted pool."""


class RefKind(StrEnum):
    """What a local reference (a `used_by` key or value) points at."""

    ACTION = "action"
    WORKFLOW = "workflow"


class ActionType(StrEnum):
    """How an action runs, from the `runs.using` field of its `action.yml`."""

    COMPOSITE = "composite"
    DOCKER = "docker"
    NODE = "node"
    UNKNOWN = "unknown"


class HandoffKind(StrEnum):
    """Kinds of handoff the built-in rules and the artifact scan produce.

    A repository's own rules may use any other text, so `Handoff.kind` also accepts a plain string.
    """

    RUN_ARTIFACT = "run-artifact"
    RELEASE_ASSET = "release-asset"
    PAGES = "pages"


class RequirementKind(StrEnum):
    """What a caller must provide besides inputs."""

    ENV = "env"
    """An environment variable."""
    PERMISSION = "permission"
    """A `GITHUB_TOKEN` permission, named `scope: level`."""


class Role(StrEnum):
    """Whether a matched step sends files out of a workflow run or brings them in."""

    EXIT = "exit"
    ENTRY = "entry"


class WorkflowScope(StrEnum):
    """Who a workflow is written for."""

    SHARED = "shared"
    """Other repositories call it."""
    REPOSITORY = "repository"
    """Only the repository that holds it uses it."""


class SkippedKind(StrEnum):
    """What a file that could not be read was meant to be."""

    ACTION = "action"
    WORKFLOW = "workflow"


@dataclass(frozen=True, slots=True)
class Edge:
    """Work handed from one job to a job that `needs` it."""

    producer: str
    consumer: str
    files: tuple[str, ...]
    """Names of the artifacts the producer uploads and the consumer downloads."""
    values: tuple[str, ...]
    """Names of the producer's outputs the consumer reads."""
    uncertain: bool = False
    """Whether a file was matched only because an expression in a name stands for any text."""

    def to_dict(self) -> dict[str, Any]:
        """Return the JSON-ready form; `uncertain` is present only when true."""
        edge: dict[str, Any] = {
            "from": self.producer,
            "to": self.consumer,
            "files": list(self.files),
            "values": list(self.values),
        }
        if self.uncertain:
            edge["uncertain"] = True
        return edge


@dataclass(frozen=True, slots=True)
class Handoff:
    """A file leaving the workflow run (exit) or brought into it (entry)."""

    job: str
    kind: HandoffKind | str
    name: str
    via: str
    """What carries the handoff: the local action a rule names (`action:` rules), else `step` for a
    step written in the job or the local action that holds the step; `workflow <key>` for a called
    workflow."""
    condition: str | None = None
    """The `if` of the step, kept for run artifacts."""
    uncertain: bool = False
    """Whether the row rests on a guess: the name of an uploaded artifact holds an expression, or
    the run an entry reads from is only known at run time."""

    def to_dict(self) -> dict[str, Any]:
        """Return the JSON-ready form; `if` and `uncertain` are present only when set."""
        row: dict[str, Any] = {
            "job": self.job,
            "kind": str(self.kind),
            "name": self.name,
            "via": self.via,
        }
        if self.condition is not None:
            row["if"] = self.condition
        if self.uncertain:
            row["uncertain"] = True
        return row


@dataclass(slots=True)
class Handoffs:
    """How the jobs of one workflow hand work over, and what crosses the run's boundary."""

    edges: list[Edge] = field(default_factory=list)
    exits: list[Handoff] = field(default_factory=list)
    entries: list[Handoff] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        """Return the JSON-ready form."""
        return {
            "edges": [edge.to_dict() for edge in self.edges],
            "exits": [row.to_dict() for row in self.exits],
            "entries": [row.to_dict() for row in self.entries],
        }


@dataclass(frozen=True, slots=True)
class Requirement:
    """Something the caller of an action must provide besides its inputs."""

    kind: RequirementKind
    name: str
    """The variable name, or `scope: level` for a permission."""
    text: str
    """The sentence of the description that states it."""

    def to_dict(self) -> dict[str, Any]:
        """Return the JSON-ready form."""
        return {"kind": str(self.kind), "name": self.name, "text": self.text}


@dataclass(slots=True)
class Action:
    """A local action read from an `action.yml`."""

    name: str | None
    description: str | None
    inputs: YamlMapping
    outputs: YamlMapping
    runs: YamlMapping
    type: ActionType
    using: str
    """The raw `runs.using` value."""
    source: str
    """Path of the file from the repository root."""
    requirements: list[Requirement] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        """Return the JSON-ready form."""
        return {
            "name": self.name,
            "description": self.description,
            "inputs": deepcopy(self.inputs),
            "outputs": deepcopy(self.outputs),
            "runs": deepcopy(self.runs),
            "type": str(self.type),
            "using": self.using,
            "source": self.source,
            "requirements": [item.to_dict() for item in self.requirements],
        }


@dataclass(slots=True)
class Workflow:
    """A workflow read from `.github/workflows`."""

    name: str | None
    on: Any
    """The `on` key as written: a string, a list or a mapping."""
    triggers: list[str]
    reusable: bool
    """Whether it declares `workflow_call`."""
    scope: WorkflowScope
    """Shared when it is reusable, unless a comment of its author keeps it to the repository."""
    os: list[RunnerOs]
    """Distinct systems of the jobs, in order of first appearance."""
    permissions: Any
    concurrency: Any
    jobs: dict[str, YamlMapping]
    """Each job as written."""
    job_os: dict[str, RunnerOs]
    """The system of each job, by job id; the JSON shows it as an `os` entry of the job."""
    source: str
    leading_comment: str | None
    handoffs: Handoffs = field(default_factory=Handoffs)
    env: YamlMapping = field(default_factory=dict)
    """The `env` of the workflow as written; it is not part of the JSON."""
    settings: YamlMapping = field(default_factory=dict)
    """Every top-level key except `name`, `on` and `jobs`, as written; not part of the JSON."""

    def to_dict(self) -> dict[str, Any]:
        """Return the JSON-ready form; each job gets its system under `os`."""
        return {
            "name": self.name,
            "on": deepcopy(self.on),
            "triggers": list(self.triggers),
            "reusable": self.reusable,
            "scope": str(self.scope),
            "os": [str(system) for system in self.os],
            "permissions": deepcopy(self.permissions),
            "concurrency": deepcopy(self.concurrency),
            "jobs": {
                job_id: {**deepcopy(job), "os": str(self.job_os[job_id])}
                for job_id, job in self.jobs.items()
            },
            "source": self.source,
            "leading_comment": self.leading_comment,
            "handoffs": self.handoffs.to_dict(),
        }


@dataclass(frozen=True, slots=True)
class Skipped:
    """A file that could not be used, with the reason."""

    path: str
    kind: SkippedKind
    reason: str

    def to_dict(self) -> dict[str, Any]:
        """Return the JSON-ready form."""
        return {"path": self.path, "kind": str(self.kind), "reason": self.reason}


@dataclass(slots=True)
class Model:
    """Everything read from one repository."""

    repository: str | None
    """`owner/name`, when known."""
    version: str | None
    ref: str | None
    actions: dict[str, Action] = field(default_factory=dict)
    workflows: dict[str, Workflow] = field(default_factory=dict)
    used_by: dict[str, list[str]] = field(default_factory=dict)
    """`action:<key>` or `workflow:<key>` to the sorted users of the same repository."""
    skipped: list[Skipped] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        """Return the JSON-ready form."""
        return {
            "repository": self.repository,
            "version": self.version,
            "ref": self.ref,
            "actions": {key: action.to_dict() for key, action in self.actions.items()},
            "workflows": {key: workflow.to_dict() for key, workflow in self.workflows.items()},
            "used_by": {target: list(users) for target, users in self.used_by.items()},
            "skipped": [item.to_dict() for item in self.skipped],
        }
