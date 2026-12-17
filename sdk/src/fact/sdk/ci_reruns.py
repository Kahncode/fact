"""
Re-running CI that failed outside the change, a component of the run (`docs/spec/change-sets.md`, Fixing CI).

The CI loop (`fact.sdk.change_set_ci`) arms it with the failed CI before a fix (`arm`), and the default `ci_fix` slot
gives the fix session its `hand_back` (`fact.sdk.sessions.HandBack`). When the session answers `blocked` with a
`temporary_cause` (`fact.core.ci_reruns`), `hand_back`:

- leaves it to the session's rules (resumed once, then a person asked) when the failed head commit was re-run already:
  at most one re-run per head commit;
- asks a person at once, the question saying why, when a failed check is not a GitHub Actions job or the re-run is
  refused (the App lacks `actions: write`, `fact.worker.activities.ci_rerun`);
- else re-runs the failed jobs (`rerun_ci`, its own step in the stage `rerun_ci`), files each flaky test at once
  (`fact.core.flaky_tests`, through `file_follow_ups` in the stage `follow_ups`: a new idea, an occurrence added to its
  open idea, or nothing when an open task covers it), and takes the result back: the session is neither resumed nor
  asked about, and the loop waits for CI again (`take`) without counting a fix.

Once CI was read again, `settle` records on the re-run step whether it passed (`ci_passed`) and on each flaky test's
idea whether its job passed. Filing and recording never block the run: a failure is logged. A dry run re-runs and files
nothing. The state is workflow state, replayed by Temporal; the activity is idempotent across retries.

`CIRerunSteps` uses the run's `input`, `prs`, `next_attempt`, `activity`, `record`, `human.note_outcome` and
`lifecycle.record_tasks`.
"""

from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from temporalio import workflow
from temporalio.exceptions import ActivityError

with workflow.unsafe.imports_passed_through():
    from fact.core.activity_contract import FILE_FOLLOW_UPS, READ_OPEN_TASKS, RECORD_STEP_OUTCOME, RERUN_CI
    from fact.core.ci_reruns import RerunCIInput, RerunCIResult, RerunJob, TemporaryCause, temporary_cause
    from fact.core.enums import HumanNeed, StepOutcome
    from fact.core.flaky_tests import FlakyFiling, FlakyOccurrence, flaky_filing, rerun_append
    from fact.core.follow_ups import FileFollowUpsInput, FileFollowUpsResult, OpenTasks, OpenTasksInput
    from fact.core.step_inputs import StepOutcomeInput
    from fact.core.types import PRRef, StepResult
    from fact.sdk.component import Component
    from fact.sdk.follow_ups import FOLLOW_UPS_STAGE, origin_link
    from fact.sdk.sessions import HANDED_BACK

if TYPE_CHECKING:
    from fact.sdk.run import Run

RERUN_STAGE = "rerun_ci"
Failed = list[tuple[PRRef, StepResult]]


@dataclass
class Rerun:
    """A re-run that started: what `rerun_ci` did, the failed CI it re-ran, and each flaky test filed (idea key)."""

    result: RerunCIResult
    failed: Failed
    filed: list[tuple[str, FlakyOccurrence]] = field(default_factory=list)


def rerun_jobs(failed: Failed) -> tuple[list[RerunJob], list[str]]:
    """Return the failed GitHub Actions jobs, and the name of each failed check that is not one (none can re-run)."""
    jobs: list[RerunJob] = []
    others: list[str] = []
    for pr, step in failed:
        failures = step.outputs.get("failures")
        if not isinstance(failures, list) or not failures:
            others.append(f"CI on {pr.url}")
            continue
        for f in failures:
            name = str(f.get("name") or "")
            if isinstance(f.get("job_id"), int) and not f.get("rejected"):
                jobs.append(RerunJob(repo=pr.repo, job_id=f["job_id"], name=name, url=str(f.get("url") or "")))
            else:
                others.append(name)
    return jobs, others


def with_note(result: StepResult, note: str) -> StepResult:
    """Return the blocked result with `note` added to what a person is asked (`fact.sdk.asking.need_of`)."""
    outputs = dict(result.outputs)

    def text(name: str) -> str:
        value = outputs.get(name)
        return value.strip() if isinstance(value, str) else ""

    asked = "action" if outputs.get("human_need") == HumanNeed.ACTION and text("action") else ""
    asked = asked or ("question" if text("question") else "blocker")
    outputs[asked] = f"{text(asked)}\n\n{note}".strip()
    return result.model_copy(update={"outputs": outputs})


class CIRerunSteps(Component):
    def __init__(self, run: Run) -> None:
        super().__init__(run)
        self.rerun_heads: set[tuple[str, str]] = set()  # (repo, head SHA) re-run once: never again
        self.failed: Failed = []  # the failed CI the current fix session got
        self.started: Rerun | None = None  # a re-run `hand_back` started, for the CI loop to `take`

    def arm(self, failed: Failed) -> str:
        """Note the failed CI the next fix gets; return what its context says when its jobs were re-run already."""
        self.failed = list(failed)
        again = [f"{pr.repo}@{pr.head_sha[:12]}" for pr, _ in failed if (pr.repo, pr.head_sha) in self.rerun_heads]
        if not again:
            return ""
        return (
            "## The failed jobs were re-run already\n\n"
            f"fact re-ran the failed jobs once on this commit ({', '.join(again)}), for a cause outside the change, and"
            " CI failed again. It does not re-run them a second time: look for the cause in the change first. If it"
            " is still outside the change, answer `blocked`, and a person is asked."
        )

    def take(self) -> Rerun | None:
        """Return the re-run the last fix session's answer started, once; None when it started none."""
        started, self.started = self.started, None
        return started

    async def hand_back(self, result: StepResult) -> StepResult | None:
        """Re-run CI for a blocked fix's temporary cause and take its result back; see the module."""
        cause = temporary_cause(result.outputs)
        heads = {(pr.repo, pr.head_sha) for pr, _ in self.failed}
        if cause is None or not self.failed or self.run.input.dry or heads & self.rerun_heads:
            return None
        jobs, others = rerun_jobs(self.failed)
        if others or not jobs:
            names = ", ".join(others) or "none"
            return with_note(result, f"fact could not re-run CI: it re-runs GitHub Actions jobs only, not {names}.")
        try:
            rerun = await self._request(jobs, cause)
        except ActivityError as exc:
            return with_note(result, f"fact could not re-run the failed jobs: {exc.cause or exc}")
        if rerun.refused is not None:
            return with_note(result, rerun.refused)
        self.rerun_heads |= heads
        filed = await self._file(cause) if cause.flaky_tests else []
        self.started = Rerun(rerun, list(self.failed), filed)
        return result.model_copy(update={"outputs": {**result.outputs, HANDED_BACK: True}})

    async def settle(self, rerun: Rerun, results: Sequence[tuple[PRRef, StepResult]]) -> None:
        """Record whether CI passed after the re-run: on its step, and on each flaky test's idea."""
        run = self.run
        passed = all(r.outcome == StepOutcome.PASSED for _, r in results)
        if rerun.result.step_id is not None:
            outputs = {**rerun.result.outputs, "ci_passed": passed}
            spec = StepOutcomeInput(run_id=run.input.run_id, step_id=rerun.result.step_id, outputs=outputs)
            await run.record(RECORD_STEP_OUTCOME, spec)
        ended = not any(r.outputs.get("timed_out") for _, r in results)
        failing = {str(f.get("name")) for _, r in results for f in _failures(r)}
        appends = [rerun_append(k, s, passed=passed or (ended and s.job not in failing)) for k, s in rerun.filed]
        if appends:
            await self._write(FlakyFiling(appends=appends))

    async def _request(self, jobs: list[RerunJob], cause: TemporaryCause) -> RerunCIResult:
        run = self.run
        attempt = run.next_attempt(RERUN_STAGE)
        prs = [pr for pr, _ in self.failed]
        spec = RerunCIInput(
            run_id=run.input.run_id, stage_id=RERUN_STAGE, attempt=attempt, prs=prs, jobs=jobs, cause=cause
        )
        rerun = await run.activity(RERUN_CI, spec, RerunCIResult)
        run.human.note_outcome(RERUN_STAGE, attempt, StepOutcome.NEEDS_HUMAN if rerun.refused else StepOutcome.PASSED)
        return rerun

    async def _file(self, cause: TemporaryCause) -> list[tuple[str, FlakyOccurrence]]:
        """File each flaky test (new idea, occurrence on its idea, or covered); return each idea's key."""
        run = self.run
        try:
            spec = OpenTasksInput(run_id=run.input.run_id, project=run.input.project)
            open_tasks = await run.activity(READ_OPEN_TASKS, spec, OpenTasks)
        except ActivityError as exc:  # filed as new: an idea too many beats a flake lost
            workflow.logger.warning("open tasks not read for the flaky tests: %s", exc.cause or exc)
            open_tasks = OpenTasks()
        names = {str(f.get("url")): (pr, str(f.get("name"))) for pr, r in self.failed for f in _failures(r)}
        filed: list[tuple[str, FlakyOccurrence]] = []
        for test in cause.flaky_tests:
            pr, job = names.get(test.job_url, (self.failed[0][0], test.job_url or "an unnamed job"))
            seen = FlakyOccurrence(
                test=test,
                job=job,
                prs=[p for p, _ in self.failed],
                run_id=run.input.run_id,
                origin=origin_link(run.input),
                head_sha=pr.head_sha,
            )
            written = await self._write(flaky_filing(seen, open_tasks))
            key = next(iter(written.created.values()), None) or next(iter(written.appended), None)
            if key is not None:
                filed.append((key, seen))
        return filed

    async def _write(self, filing: FlakyFiling) -> FileFollowUpsResult:
        """Write a filing through `file_follow_ups` (idempotent by its markers); nothing written when it fails."""
        run = self.run
        spec = FileFollowUpsInput(
            run_id=run.input.run_id,
            project=run.input.project,
            stage_id=FOLLOW_UPS_STAGE,
            attempt=run.next_attempt(FOLLOW_UPS_STAGE, deadline=False),
            proposal=filing.proposal,
            appends=filing.appends,
            covered=filing.covered,
        )
        try:
            written = await run.activity(FILE_FOLLOW_UPS, spec, FileFollowUpsResult)
        except ActivityError as exc:
            workflow.logger.warning("flaky test not filed for run %s: %s", spec.run_id, exc.cause or exc)
            return FileFollowUpsResult()
        run.human.note_outcome(FOLLOW_UPS_STAGE, spec.attempt, StepOutcome.PASSED)
        if written.created or written.appended:
            await run.lifecycle.record_tasks(written.created, written.appended)
        return written


def _failures(result: StepResult) -> list[dict]:
    failures = result.outputs.get("failures")
    return [f for f in failures if isinstance(f, dict)] if isinstance(failures, list) else []
