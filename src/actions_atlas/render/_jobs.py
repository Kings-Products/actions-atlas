"""The Jobs section: what the graph does not show about each job."""

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any

from ..model import RunnerOs
from ._context import SiteContext
from ._links import PageLinks
from ._names import dom_id
from ._runners import job_runner
from ._text import as_list, condition_of, mapping, show
from ._views import FactKind, JobFact, JobInfo, JobsBody


def permissions_text(value: Any) -> str | None:
    """Permissions as one line: a keyword as written, or `scope: level` pairs."""
    if value is None:
        return None
    if isinstance(value, str):
        return value
    if not value:
        return "none ({})"
    return ", ".join(f"{scope}: {level}" for scope, level in mapping(value).items())


def _pairs(values: Any) -> tuple[tuple[str, str], ...]:
    return tuple((str(k), show(v)) for k, v in mapping(values).items())


def _matrix_facts(strategy: dict[str, Any]) -> list[JobFact]:
    matrix = strategy.get("matrix")
    if isinstance(matrix, dict):
        return [
            JobFact(
                f"Matrix · {axis}",
                text=values if isinstance(values, str) else json.dumps(values),
            )
            for axis, values in matrix.items()
        ]
    return [JobFact("Matrix", text=str(matrix))] if matrix else []


def _environment_name(environment: Any) -> str:
    return (
        str(mapping(environment).get("name", ""))
        if isinstance(environment, dict)
        else str(environment)
    )


def _job_facts(
    ctx: SiteContext, links: PageLinks, job: dict[str, Any], system: RunnerOs
) -> tuple[JobFact, ...]:
    facts = []
    runner = job_runner(ctx, links, job, system)
    if runner:
        facts.append(
            JobFact("Calls" if "uses" in job else "Runs on", FactKind.RUNNER, runner=runner)
        )
    needs = ", ".join(map(str, as_list(job.get("needs"))))
    facts.append(JobFact("Needs", text=needs or "—"))
    permissions = permissions_text(job.get("permissions"))
    if permissions:
        facts.append(JobFact("Permissions", text=permissions))
    strategy = mapping(job.get("strategy"))
    facts += _matrix_facts(strategy)
    if "fail-fast" in strategy:
        facts.append(JobFact("Fail fast", text=show(strategy["fail-fast"])))
    if job.get("environment"):
        facts.append(JobFact("Environment", text=_environment_name(job["environment"])))
    if job.get("timeout-minutes"):
        facts.append(JobFact("Timeout", text=f"{job['timeout-minutes']} min"))
    condition = condition_of(job)
    if condition:
        facts.append(JobFact("Condition", FactKind.EXPRESSION, text=f"if: {condition}", wide=True))
    facts += _pair_fact("With", job.get("with"))
    facts += _pair_fact("Secrets", job.get("secrets"), count=False)
    facts += _pair_fact("Outputs", job.get("outputs"))
    return tuple(facts)


def _pair_fact(label: str, value: Any, count: bool = True) -> list[JobFact]:
    """A `key: value` list for a mapping, the value as text for anything else, nothing if empty."""
    if isinstance(value, dict) and value:
        shown = f"{label} · {len(value)}" if count else label
        return [JobFact(shown, FactKind.PAIRS, pairs=_pairs(value), wide=True)]
    if value and not isinstance(value, dict):
        return [JobFact(label, text=show(value), wide=True)]
    return []


def jobs_body(
    ctx: SiteContext,
    links: PageLinks,
    page_id: str,
    jobs: dict[str, Any],
    job_os: Mapping[str, RunnerOs],
) -> JobsBody:
    """One block of facts per job."""
    return JobsBody(
        tuple(
            JobInfo(
                job_id,
                dom_id(page_id, "job", job_id),
                _job_facts(ctx, links, mapping(job), job_os[job_id]),
            )
            for job_id, job in jobs.items()
        )
    )
