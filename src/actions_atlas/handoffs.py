"""How the jobs of a workflow hand work over: edges between jobs, and what enters or leaves the run.

Uploads and rule matches found inside local composite actions and inside local reusable workflows
are attributed to the job that calls them. `${{ inputs.x }}` in those is resolved against the
caller's `with`, then the input default; at the top level of a workflow it is left as written.
"""

from __future__ import annotations

import fnmatch
import re
from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Any

from actions_atlas.model import Action, Workflow
from actions_atlas.references import Resolver
from actions_atlas.rules import Rule

_INPUT_EXPRESSION = re.compile(r"\$\{\{\s*inputs\.([\w-]+)\s*\}\}")
UPLOAD_ARTIFACT = "actions/upload-artifact"
DOWNLOAD_ARTIFACT = "actions/download-artifact"
RUN_ARTIFACT = "run-artifact"

Context = dict[str, str] | None


@dataclass
class Scan:
    """What one job uploads, downloads, sends out of the run and takes into it, in step order."""

    uploads: list[str] = field(default_factory=list)
    downloads: list[tuple[str | None, str | None]] = field(default_factory=list)
    exits: list[dict[str, Any]] = field(default_factory=list)
    entries: list[dict[str, Any]] = field(default_factory=list)


def to_str(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


def resolve_inputs(text: str, context: Context) -> str:
    if context is None:
        return text
    return _INPUT_EXPRESSION.sub(lambda m: context.get(m.group(1).lower(), m.group(0)), text)


def input_context(specs: Any, given: Any, parent: Context) -> dict[str, str]:
    """Value of every declared input: what the caller passed, else its default, else empty."""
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
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for item in value.values():
            yield from iter_strings(item)
    elif isinstance(value, list):
        for item in value:
            yield from iter_strings(item)


def _entry(job: str, kind: str, name: str, via: str, cond: Any = None) -> dict[str, Any]:
    entry = {"job": job, "kind": kind, "name": name, "via": via}
    if cond is not None:
        entry["if"] = to_str(cond)
    return entry


def _is_consumed(name: str, downloads: list[tuple[str | None, str | None]]) -> bool:
    for wanted, pattern in downloads:
        if wanted is not None:
            if wanted == name:
                return True
        elif pattern is None or fnmatch.fnmatchcase(name, pattern):
            return True
    return False


class Engine:
    def __init__(
        self,
        actions: dict[str, Action],
        workflows: dict[str, Workflow],
        resolver: Resolver,
        rules: tuple[Rule, ...],
    ):
        self._actions = actions
        self._workflows = workflows
        self._resolver = resolver
        self._rules = rules
        self._memo: dict[tuple[str, tuple[tuple[str, str], ...] | None], dict[str, Scan]] = {}

    def handoffs(self, key: str) -> dict[str, list[dict[str, Any]]]:
        scans = self._scan_workflow(key, None, (key,))
        exits, entries = self._leaving(scans)
        return {
            "edges": self._edges(self._workflows[key], scans),
            "exits": exits,
            "entries": entries,
        }

    def _scan_workflow(self, key: str, context: Context, stack: tuple[str, ...]) -> dict[str, Scan]:
        memo_key = (key, None if context is None else tuple(sorted(context.items())))
        if memo_key not in self._memo:
            self._memo[memo_key] = {
                job_id: self._scan_job(job_id, job, context, stack)
                for job_id, job in self._workflows[key].jobs.items()
            }
        return self._memo[memo_key]

    def _scan_job(self, job_id: str, job: dict[str, Any], context: Context, stack) -> Scan:
        scan = Scan()
        target = self._resolver.resolve(job.get("uses"))
        if target and target.startswith("workflow:") and target not in stack:
            called = target.removeprefix("workflow:")
            specs = _workflow_inputs(self._workflows[called])
            inner = self._scan_workflow(
                called, input_context(specs, job.get("with"), context), (*stack, target)
            )
            for nested in inner.values():
                scan.uploads += nested.uploads
                scan.downloads += nested.downloads
            exits, entries = self._leaving(inner)
            via = f"workflow {called}"
            scan.exits += [{**e, "job": job_id, "via": via} for e in exits]
            scan.entries += [{**e, "job": job_id, "via": via} for e in entries]
        self._scan_steps(job.get("steps"), context, None, stack, scan, job_id)
        return scan

    def _scan_steps(self, steps, context: Context, via: str | None, stack, scan: Scan, job_id: str):
        for step in steps if isinstance(steps, list) else []:
            if not isinstance(step, dict):
                continue
            uses = step.get("uses")
            given = step.get("with") if isinstance(step.get("with"), dict) else {}
            target = self._resolver.resolve(uses)
            local = (
                target.removeprefix("action:") if target and target.startswith("action:") else None
            )
            external = (
                uses.partition("@")[0].lower() if isinstance(uses, str) and not target else None
            )
            here = via or "step"

            if external == UPLOAD_ARTIFACT:
                name = resolve_inputs(to_str(given.get("name", "artifact")), context)
                # An input the caller left unset: the step is guarded by it and does not run.
                if name:
                    scan.uploads.append(name)
                    scan.exits.append(_entry(job_id, RUN_ARTIFACT, name, here, step.get("if")))
            elif external == DOWNLOAD_ARTIFACT:
                name = given.get("name")
                pattern = given.get("pattern")
                scan.downloads.append(
                    (
                        None if name is None else resolve_inputs(to_str(name), context),
                        None if pattern is None else resolve_inputs(to_str(pattern), context),
                    )
                )

            for rule in self._rules:
                if self._matches(rule, step, given, local, external, context):
                    row = _entry(job_id, rule.kind, rule.name, local if rule.action else here)
                    (scan.exits if rule.role == "exit" else scan.entries).append(row)

            action_ref = f"action:{local}"
            if local in self._actions and action_ref not in stack:
                action = self._actions[local]
                inner = input_context(action.inputs, given, context)
                self._scan_steps(
                    action.runs.get("steps"), inner, local, (*stack, action_ref), scan, job_id
                )

    @staticmethod
    def _matches(rule: Rule, step, given, local, external, context: Context) -> bool:
        if rule.action:
            found = local == rule.action
        elif rule.uses:
            found = external == rule.uses.lower()
        else:
            run = step.get("run")
            found = isinstance(run, str) and rule.run in run
        if found and rule.input:
            value = to_str(given.get(rule.input))
            found = resolve_inputs(value, context) != ""
        return found

    @staticmethod
    def _leaving(scans: dict[str, Scan]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        """Exits and entries of a whole workflow; an artifact a job downloads is not an exit."""
        downloads = [d for scan in scans.values() for d in scan.downloads]
        exits, entries = [], []
        for scan in scans.values():
            for row in scan.exits:
                if row["kind"] == RUN_ARTIFACT and _is_consumed(row["name"], downloads):
                    continue
                if row not in exits:
                    exits.append(row)
            entries += [row for row in scan.entries if row not in entries]
        return exits, entries

    @staticmethod
    def _edges(workflow: Workflow, scans: dict[str, Scan]) -> list[dict[str, Any]]:
        edges = []
        for job_id, job in workflow.jobs.items():
            needs = job.get("needs")
            for need in sorted([needs] if isinstance(needs, str) else (needs or [])):
                if need not in scans:
                    continue
                files = sorted(
                    {n for n in scans[need].uploads if _is_consumed(n, scans[job_id].downloads)}
                )
                values = _used_outputs(job, need)
                if files or values:
                    edges.append({"from": need, "to": job_id, "files": files, "values": values})
        return edges


def _workflow_inputs(workflow: Workflow) -> Any:
    call = workflow.on.get("workflow_call") if isinstance(workflow.on, dict) else None
    return call.get("inputs") if isinstance(call, dict) else None


def _used_outputs(job: dict[str, Any], need: str) -> list[str]:
    name = re.escape(need)
    pattern = re.compile(
        rf"needs(?:\.{name}|\[\s*['\"]{name}['\"]\s*\])\.outputs"
        r"(?:\.([\w-]+)|\[\s*['\"]([\w-]+)['\"]\s*\])"
    )
    found = [m.group(1) or m.group(2) for text in iter_strings(job) for m in pattern.finditer(text)]
    return sorted(set(found))
