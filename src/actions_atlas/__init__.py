"""Actions Atlas: reference documentation generated from a GitHub Actions repository.

The public API is `read_repository`, which reads a repository folder into a `Model`, and the model
types it returns.
"""

from importlib.metadata import PackageNotFoundError, version

from ._rules import ConfigError
from .model import (
    Action,
    ActionType,
    Edge,
    Handoff,
    HandoffKind,
    Handoffs,
    Model,
    RefKind,
    Requirement,
    RequirementKind,
    Role,
    RunnerOs,
    Skipped,
    SkippedKind,
    Workflow,
    WorkflowScope,
    YamlMapping,
)
from .reader import read_repository

try:
    __version__ = version("actions-atlas")
except PackageNotFoundError:  # running from a source tree that was never installed
    __version__ = "0+unknown"

__all__ = [
    "Action",
    "ActionType",
    "ConfigError",
    "Edge",
    "Handoff",
    "HandoffKind",
    "Handoffs",
    "Model",
    "RefKind",
    "Requirement",
    "RequirementKind",
    "Role",
    "RunnerOs",
    "Skipped",
    "SkippedKind",
    "Workflow",
    "WorkflowScope",
    "YamlMapping",
    "__version__",
    "read_repository",
]
