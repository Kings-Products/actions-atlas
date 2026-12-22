"""How the jobs of a workflow are shown: runner label, operating system and class."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from ..model import RunnerOs as Os
from ._context import SiteContext, UsesKind
from ._links import PageLinks
from ._text import as_list, mapping
from ._views import Runner, RunnerIcon

OS_CLASS_CALL = "call"
OS_CLASS_NONE = "none"
OS_CLASS_EXPRESSION = "expr"
_OS_LABEL = {Os.LINUX: "Linux", Os.WINDOWS: "Windows", Os.MACOS: "macOS"}
_OS_ICON = {
    Os.LINUX: "linux",
    Os.WINDOWS: "windows",
    Os.MACOS: "macos",
    Os.EXPRESSION: "variable",
}
_LISTED_OS = (Os.LINUX, Os.WINDOWS, Os.MACOS)


def runs_on_text(job: dict[str, Any]) -> str | None:
    """The `runs-on` of a job as one line: labels joined, or the runner group name."""
    declared = job.get("runs-on")
    if isinstance(declared, dict):
        labels = declared.get("labels")
        declared = labels if labels else declared.get("group")
    if declared is None:
        return None
    return ", ".join(map(str, as_list(declared)))


def os_class(job: dict[str, Any], system: Os) -> str:
    """CSS suffix of a job card: its system, `call`, `expr`, `none` or `unknown`."""
    if "uses" in job:
        return OS_CLASS_CALL
    return OS_CLASS_EXPRESSION if system == Os.EXPRESSION else str(system)


def job_runner(
    ctx: SiteContext, links: PageLinks, job: dict[str, Any], system: Os
) -> Runner | None:
    """The runner line of a job: the reusable workflow it calls, or the machine it runs on."""
    if "uses" in job:
        target = ctx.resolve_uses(job["uses"])
        if target.kind is UsesKind.WORKFLOW:
            label, href, noun = target.target, links.workflow(target.target), "reusable workflow"
        elif target.kind is UsesKind.ACTION:
            label, href, noun = target.target, links.action(target.target), "action"
        else:
            label, href, noun = str(job["uses"]), target.target, "reusable workflow"
        return Runner(label, f"Calls the {noun} {label}", "workflow", href, noun)
    label = runs_on_text(job)
    if label is None:
        return None
    name = _OS_LABEL.get(system, "Expression" if system == Os.EXPRESSION else "Runner")
    return Runner(label, f"{name}: {label}", _OS_ICON.get(system))


def runner_icons(jobs: dict[str, Any], job_os: Mapping[str, Os]) -> tuple[RunnerIcon, ...]:
    """One icon per operating system the jobs run on, in a fixed order."""
    labels: dict[Os, set[str]] = {}
    for job_id, job in jobs.items():
        system = job_os[job_id]
        text = runs_on_text(mapping(job))
        if system in _LISTED_OS and text:
            labels.setdefault(system, set()).add(text)
    return tuple(
        RunnerIcon(
            str(system),
            _OS_LABEL[system],
            f"{_OS_LABEL[system]}: {', '.join(sorted(labels[system]))}",
        )
        for system in _LISTED_OS
        if system in labels
    )
