"""Data model of a read repository. Every class is JSON-serialisable through `to_dict`."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass
class Action:
    name: str | None
    description: str | None
    inputs: dict[str, Any]
    outputs: dict[str, Any]
    runs: dict[str, Any]
    type: str
    using: str
    source: str


@dataclass
class Workflow:
    name: str | None
    on: Any
    triggers: list[str]
    reusable: bool
    os: list[str]
    permissions: Any
    concurrency: Any
    jobs: dict[str, Any]
    source: str
    leading_comment: str | None
    handoffs: dict[str, list[dict[str, Any]]] = field(
        default_factory=lambda: {"edges": [], "exits": [], "entries": []}
    )


@dataclass
class Skipped:
    path: str
    kind: str
    reason: str


@dataclass
class Model:
    repository: str | None
    version: str | None
    ref: str | None
    actions: dict[str, Action] = field(default_factory=dict)
    workflows: dict[str, Workflow] = field(default_factory=dict)
    used_by: dict[str, list[str]] = field(default_factory=dict)
    skipped: list[Skipped] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
