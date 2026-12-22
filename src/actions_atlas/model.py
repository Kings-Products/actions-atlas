"""Typed model of a read repository.

Everything the reader derives is a dataclass or an enum. Raw YAML content that is passed through
untouched (jobs, steps, inputs as written in the file) stays in plain mappings, aliased as
`YamlMapping`. `Model.to_dict` gives the JSON-ready form; enum members serialise as their value.
"""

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


class Role(StrEnum):
    """Whether a matched step sends files out of a workflow run or brings them in."""

    EXIT = "exit"
    ENTRY = "entry"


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

    def to_dict(self) -> dict[str, Any]:
        """Return the JSON-ready form."""
        return {
            "from": self.producer,
            "to": self.consumer,
            "files": list(self.files),
            "values": list(self.values),
        }


@dataclass(frozen=True, slots=True)
class Handoff:
    """A file leaving the workflow run (exit) or brought into it (entry)."""

    job: str
    kind: HandoffKind | str
    name: str
    via: str
    """`step`, the local action that holds the step, or `workflow <key>` for a called workflow."""
    condition: str | None = None
    """The `if` of the step, kept for run artifacts."""

    def to_dict(self) -> dict[str, Any]:
        """Return the JSON-ready form; `if` is present only when the step has a condition."""
        row: dict[str, Any] = {
            "job": self.job,
            "kind": self.kind,
            "name": self.name,
            "via": self.via,
        }
        if self.condition is not None:
            row["if"] = self.condition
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

    def to_dict(self) -> dict[str, Any]:
        """Return the JSON-ready form."""
        return {
            "name": self.name,
            "description": self.description,
            "inputs": self.inputs,
            "outputs": self.outputs,
            "runs": self.runs,
            "type": self.type,
            "using": self.using,
            "source": self.source,
        }


@dataclass(slots=True)
class Workflow:
    """A workflow read from `.github/workflows`."""

    name: str | None
    on: Any
    """The `on` key as written: a string, a list or a mapping."""
    triggers: list[str]
    reusable: bool
    os: list[RunnerOs]
    """Distinct systems of the jobs, in order of first appearance."""
    permissions: Any
    concurrency: Any
    jobs: dict[str, YamlMapping]
    """Each job as written, plus an `os` entry holding its `RunnerOs`."""
    source: str
    leading_comment: str | None
    handoffs: Handoffs = field(default_factory=Handoffs)

    def to_dict(self) -> dict[str, Any]:
        """Return the JSON-ready form."""
        return {
            "name": self.name,
            "on": self.on,
            "triggers": self.triggers,
            "reusable": self.reusable,
            "os": self.os,
            "permissions": self.permissions,
            "concurrency": self.concurrency,
            "jobs": self.jobs,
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
        return {"path": self.path, "kind": self.kind, "reason": self.reason}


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
            "used_by": self.used_by,
            "skipped": [item.to_dict() for item in self.skipped],
        }
