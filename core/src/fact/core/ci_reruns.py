"""
Re-running the CI jobs that failed outside a change (`docs/spec/change-sets.md`, Fixing CI).

A `fix_ci` session that finds CI failed for a reason outside the change answers `blocked` with a `temporary_cause`:
`infrastructure` (an outage, a network or registry error) or `flaky_test`, each flaky test with its id, its error and
its job's link (`TemporaryCause`). The change set then re-runs the failed GitHub Actions jobs of the head commit, once
per head commit, instead of asking a person (`fact.sdk.ci_reruns`), through the `rerun_ci` control activity
(`RerunCIInput`, `RerunCIResult`), reported as its own step. The step's outputs (`rerun_outputs`) record the cause, the
jobs and, once CI was read again, whether it passed (`ci_passed`), so re-runs can be counted per project and cause.
"""

from collections.abc import Mapping
from typing import Any, Literal

from fact.core.types import PRRef
from pydantic import BaseModel, ConfigDict, Field, ValidationError

TEMPORARY_CAUSE = "temporary_cause"  # the `fix_ci` answer's field
RerunCause = Literal["infrastructure", "flaky_test"]


class FlakyTest(BaseModel):
    """A test that failed for a reason outside the change: its id, its error and the link of the job it failed in."""

    model_config = ConfigDict(frozen=True)

    test: str = Field(min_length=1)
    error: str = ""
    job_url: str = ""


class TemporaryCause(BaseModel):
    """Why CI failed outside the change, as a blocked `fix_ci` session answered it; `flaky_tests` for `flaky_test`."""

    model_config = ConfigDict(frozen=True)

    cause: RerunCause
    flaky_tests: list[FlakyTest] = Field(default_factory=list)


def temporary_cause(outputs: Mapping[str, Any]) -> TemporaryCause | None:
    """Return the temporary cause an answer gave, or None when it gave none or one that does not parse."""
    value = outputs.get(TEMPORARY_CAUSE)
    if not isinstance(value, dict):
        return None
    try:
        return TemporaryCause.model_validate(value)
    except ValidationError:
        return None


class RerunJob(BaseModel):
    """A failed GitHub Actions job to re-run: its repository, its id (its check run's), its name and link."""

    model_config = ConfigDict(frozen=True)

    repo: str
    job_id: int
    name: str
    url: str = ""


class RerunCIInput(BaseModel):
    """`rerun_ci`: re-run the failed jobs of the Actions runs holding `jobs`, for `cause`, on the PRs' head commits."""

    model_config = ConfigDict(frozen=True)

    run_id: str
    stage_id: str
    attempt: int
    prs: list[PRRef]
    jobs: list[RerunJob]
    cause: TemporaryCause


class RerunCIResult(BaseModel):
    """
    What `rerun_ci` did: the jobs re-run (each failed job's id), or why it could not (`refused`), and its step.

    `jobs` holds a job whose run was re-run already, by an earlier attempt or a person: no second re-run is started.
    `outputs` are the step's, which the change set records again with `ci_passed` once CI was read. A dry run's stub
    (every field's default) re-ran nothing.
    """

    model_config = ConfigDict(frozen=True)

    jobs: list[int] = Field(default_factory=list)
    refused: str | None = None
    step_id: str | None = None
    outputs: dict[str, Any] = Field(default_factory=dict)


def rerun_outputs(spec: RerunCIInput, runs: Mapping[int, str]) -> dict[str, Any]:
    """Return the re-run step's outputs: the cause, each job (with its Actions run) and the flaky tests."""
    return {
        "cause": spec.cause.cause,
        "jobs": [{"name": j.name, "url": j.url, "job_id": j.job_id, "repo": j.repo} for j in spec.jobs],
        "runs": [{"run_id": run_id, "url": url} for run_id, url in sorted(runs.items())],
        "flaky_tests": [t.model_dump() for t in spec.cause.flaky_tests],
        "head_shas": [pr.head_sha for pr in spec.prs],
    }
