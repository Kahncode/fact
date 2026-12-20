"""
`wait_for_ci`: one poll of the wait for CI on a PR's head commit; the workflow sleeps on a timer between polls.

The workflow polls every `CI_POLL` (30 s) until a poll ends the wait, passing each poll the wait's start, how long it
has waited and whether every check was complete at the previous poll; no activity is held for the wait. A poll reads the
commit's check runs and commit statuses and keeps only those the default branch's rules count
(`fact.worker.merge_rules`). Where the rules require checks, only those count, a required check not reported yet is
pending, and the wait ends at the first poll where all are complete. Where they require none, GitHub Actions' checks
count, and the wait ends once all are complete on two polls in a row. Either way it ends once `timeout_s` passed; a
transient GitHub error only skips a poll. The first poll shows the wait as a running `github`
step; the poll that ends it reports the step, from the wait's start. On a timeout, checks that already failed are
reported as failures, else the step says `timed_out`. A failed GitHub Actions job's log goes to the artifact store; an
excerpt of it that shows where it failed (`fact.worker.ci_excerpt`, at most `EXCERPT_BYTES`) goes in the step's
`outputs["failures"]` (and as much as fits in its summary), for the fix session, which also gets the whole log in its
workspace (`fact.worker.activities.ci_logs`).
While no counted check has appeared, each poll also reads the PR: one that conflicts with its base (`mergeable_state`
`dirty`) gets no `pull_request` workflow from GitHub, so the step fails at once with `outputs.conflict`. Where no check is
required, a PR that does not conflict passes at once when its commit has no workflow file, else once no check came
within `no_checks_grace_s` (`fact.worker.activities.ci_polls`). Every poll first reads the PR's head: one outside the run's
own commits (`own_heads`, `fact.worker.pr_heads`) ends the wait `needs_human` at once, CI green or red, and the poll
returns that head, for the workflow to end the run (`fact.sdk.heads`). Unchanged checks are read with their ETag across polls
(`fact.worker.poll_cache`).
Jobs re-run before the wait (`rerun_jobs`, `fact.sdk.ci_reruns`) are still listed with their failure until GitHub lists
their new attempt, under a new id: the poll counts them as pending, so the wait never ends on the previous attempt.
A job held by a deployment protection rule (`fact.worker.ci_checks.approval_waits`) waits for a person, not for CI: it
never keeps the wait open nor counts toward `timeout_s`. The wait ends once every other check is complete, as usual,
with `outputs["awaiting_approval"]` (`[{check, environment, url}]`, the Actions run where a person reviews the
deployment) on top of what it found, so the change set goes on to a person's review. A rejected deployment is a failed
check whose summary names the environment and who rejected it.
"""

from collections.abc import Collection
from dataclasses import replace
from typing import Any

import httpx
from fact.core.activity_contract import WAIT_FOR_CI
from fact.core.change_set_inputs import CIPoll, WaitForCIInput
from fact.core.enums import StepExecutor, StepOutcome
from fact.core.github import ETagCache, GitHubAccess, GitHubError
from fact.core.github.checks import CICheck
from fact.core.payload_text import limit_text
from fact.core.types import SUMMARY_MAX_BYTES, BranchHead
from fact.worker.activities.ci_polls import PERMANENT_STATUSES, CIPolls, Ending
from fact.worker.ci_checks import ApprovalWait, job_log, rejection
from fact.worker.ci_excerpt import excerpt
from fact.worker.poll_cache import PollCache
from fact.worker.pr_heads import foreign
from fact.worker.reporting import StepContext, StepReporter
from temporalio import activity
from temporalio.exceptions import ApplicationError

EXCERPT_BYTES = 4096  # of each failed job's log handed to the fix session: where it failed
MAX_LOGS = 10  # failed jobs whose logs are downloaded; the rest are named only
NO_APP = "GitHub App not configured: set FACT_GITHUB_APP_ID and FACT_GITHUB_APP_PRIVATE_KEY_PATH"


def _non_retryable(message: str) -> ApplicationError:
    return ApplicationError(message, non_retryable=True)


def _summary(failures: list[dict[str, Any]], total: int, sha: str) -> str:
    names = ", ".join(f"{f['name']} ({f.get('rejected') or f['conclusion']})" for f in failures)
    text = f"{len(failures)} of {total} CI checks failed on {sha[:12]}: {names}"
    for f in failures:
        text += f"\n\n{f['name']}:\n{f['log_excerpt']}"
    return limit_text(text, SUMMARY_MAX_BYTES)


def _awaiting_rerun(checks: list[CICheck], rerun_jobs: Collection[int]) -> list[CICheck]:
    """Return the checks with each re-run job's previous attempt pending: its new attempt has not been listed yet."""
    return [replace(c, status="queued", conclusion=None) if c.job_id in rerun_jobs else c for c in checks]


def _taken_over(head: BranchHead) -> Ending:
    """End the wait `needs_human`: the PR's head is a commit the run did not push, so its CI is not fact's to read."""
    by = f" by {head.author}" if head.author else ""
    summary = (
        f"{head.repo}: {head.branch} has a commit fact did not push, {head.sha[:12]}{by}: the branch was taken over"
    )

    async def end(step: StepContext) -> None:
        step.log(summary)
        step.finish(StepOutcome.NEEDS_HUMAN, summary, {"taken_over": head.sha, "author": head.author})

    return end


class CIActivities(CIPolls):
    """Control zone: reads CI with the GitHub App and reports the wait as a step."""

    def __init__(self, github: GitHubAccess | None, reporter: StepReporter) -> None:
        self._github = github
        self._reporter = reporter
        self._etags: PollCache[tuple[str, str, str], ETagCache] = PollCache(lambda _: ETagCache())

    @activity.defn(name=WAIT_FOR_CI)
    async def wait_for_ci(self, spec: WaitForCIInput) -> CIPoll:
        """Poll CI once: the step's result if this poll ends the wait, else whether every check is complete."""
        if self._github is None:
            raise _non_retryable(NO_APP)
        try:
            return await self._once(self._github, spec)
        except GitHubError as exc:
            if exc.status_code in PERMANENT_STATUSES:
                raise _non_retryable(str(exc)) from exc
            raise

    async def _once(self, github: GitHubAccess, spec: WaitForCIInput) -> CIPoll:
        pr = spec.pr
        if spec.poll == 1:
            await self._reporter.open_step(
                spec.run_id, spec.stage_id, StepExecutor.GITHUB, spec.attempt, spec.started_at
            )
        notes: list[str] = []  # for the step's log, if this poll ends the wait
        etags = self._etags.get((spec.run_id, pr.repo, pr.head_sha))
        head = await self._head(github, spec, notes, etags)
        if head is not None and foreign(head, spec.own_heads):
            return (await self._end(spec, notes, _taken_over(head))).model_copy(update={"head": head})
        polled = await self._poll(github, pr, notes, etags)
        checks, waits = (polled.checks, polled.waits) if polled is not None else (None, [])
        if checks is not None and spec.rerun_jobs:
            checks = _awaiting_rerun(checks, set(spec.rerun_jobs))
        done = spec.done_before
        if polled is not None and checks is not None:
            awaiting = {w.check for w in waits}  # waiting for a person's approval, not for CI
            done = bool(checks) and all(c.done for c in checks if c.name not in awaiting)
            # the required checks are named, so the first poll they all completed decides; with none required, twice
            # in a row: suites that start late (`needs:`, other workflows) had time
            if done and (spec.done_before or polled.rules.requires_checks):
                return await self._end(spec, notes, lambda step: self._finish(github, spec, step, checks, waits))
            ending = None if polled.reported else await self._no_checks(github, spec, notes, polled.rules)
            if ending is not None:
                return await self._end(spec, notes, ending)
        if spec.waited_s >= spec.timeout_s:
            return await self._end(
                spec, notes, lambda step: self._finish(github, spec, step, checks, waits, timed_out=True)
            )
        return CIPoll(done=done, head=head)

    async def _end(self, spec: WaitForCIInput, notes: list[str], ending: Ending) -> CIPoll:
        """Report the wait's step, from its start, and return its result."""
        pr = spec.pr
        inputs = {"pr": pr.url, "head_sha": pr.head_sha}
        reporting = self._reporter.step(
            spec.run_id, spec.stage_id, StepExecutor.GITHUB, spec.attempt, started_at=spec.started_at, inputs=inputs
        )
        async with reporting as step:
            step.log(f"waited {spec.waited_s:.0f}s for CI on {pr.repo}@{pr.head_sha} ({pr.url}), {spec.poll} polls")
            for note in notes:
                step.log(note)
            await ending(step)
        return CIPoll(result=step.result, done=True)

    async def _finish(  # noqa: PLR0913 - the wait, its step, and what the last poll read
        self,
        github: GitHubAccess,
        spec: WaitForCIInput,
        step: StepContext,
        checks: list[CICheck] | None,
        waits: list[ApprovalWait],
        *,
        timed_out: bool = False,
    ) -> None:
        """
        Report the result; on a timeout, failures already known still go to a fix.

        Checks waiting for a deployment approval are neither pending nor failed: they go in `awaiting_approval`.
        """
        if checks is None:  # the last poll could not read CI, and the time is up
            summary = f"CI could not be read after {spec.waited_s / 60:.0f} min"
            step.log(summary)
            step.finish(StepOutcome.FAILED_CHECKS, summary, {"timed_out": True, "pending": []})
            return
        awaiting = {w.check for w in waits}
        failed = [c for c in checks if c.failed]
        pending = [c.name for c in checks if not c.done and c.name not in awaiting]
        approvals = {"awaiting_approval": [w.output() for w in waits]} if waits else {}
        for c in checks:
            step.log(f"{c.name}: {c.conclusion or c.status}")
        for w in waits:
            step.log(f"{w.check}: waits for a person to approve the deployment to {w.environment}: {w.url}")
        if timed_out and pending and not failed:
            summary = f"CI still running after {spec.waited_s / 60:.0f} min: {', '.join(pending)}"
            step.log(summary)
            step.finish(StepOutcome.FAILED_CHECKS, summary, {"timed_out": True, "pending": pending, **approvals})
            return
        if not failed:
            sha = spec.pr.head_sha[:12]
            if not waits:
                step.finish(StepOutcome.PASSED, f"{len(checks)} CI checks passed on {sha}")
                return
            held = ", ".join(sorted({f"{w.check} ({w.environment})" for w in waits}))
            summary = (
                f"{len(checks) - len(awaiting)} CI checks passed on {sha}; waiting for a deployment approval: {held}"
            )
            step.finish(StepOutcome.PASSED, summary, {"head_sha": spec.pr.head_sha, "checks": len(checks), **approvals})
            return
        token = await github.installation_token(spec.pr.repo)
        async with github.api_client(token.token) as client:
            failures = []
            for i, check in enumerate(failed):
                failures.append(await self._failure(client, spec, step, check, fetch=i < MAX_LOGS))
        outputs = {
            "head_sha": spec.pr.head_sha,
            "checks": len(checks),
            "failures": failures,
            "pending": pending,
            **approvals,
        }
        step.finish(StepOutcome.FAILED_CHECKS, _summary(failures, len(checks), spec.pr.head_sha), outputs)

    async def _failure(
        self, client: httpx.AsyncClient, spec: WaitForCIInput, step: StepContext, check: CICheck, *, fetch: bool
    ) -> dict[str, Any]:
        """Describe a failed check for the fix session: an excerpt of its job log (whole as an artifact), else its output."""
        failure: dict[str, Any] = {"name": check.name, "conclusion": check.conclusion, "url": check.url}
        if check.job_id is not None:  # an Actions job: one a re-run can start again (`fact.sdk.ci_reruns`)
            failure["job_id"] = check.job_id
        text = check.output
        if fetch and check.job_id is not None and (rejected := await self._rejection(client, spec, step, check)):
            failure["rejected"] = rejected
            failure["log_excerpt"] = rejected
            return failure
        if fetch and check.job_id is not None:
            try:
                text = await job_log(client, spec.pr.repo, check.job_id)
            except (GitHubError, httpx.HTTPError) as exc:  # logs expired or not reachable: the output will do
                step.log(f"{check.name}: no job log ({exc})")
            else:
                path = step.log_path.parent / f"job-{check.job_id}.log"
                path.write_text(text, encoding="utf-8", newline="\n")
                failure["log_ref"] = await step.attach(path.name, path)
        failure["log_excerpt"] = excerpt(text, EXCERPT_BYTES)
        return failure

    @staticmethod
    async def _rejection(
        client: httpx.AsyncClient, spec: WaitForCIInput, step: StepContext, check: CICheck
    ) -> str | None:
        """Who rejected the deployment the failed job waited for (`ci_checks.rejection`); None if not read or none."""
        assert check.job_id is not None  # noqa: S101 - an Actions job
        try:
            return await rejection(client, spec.pr.repo, check.job_id)
        except (GitHubError, httpx.HTTPError) as exc:
            step.log(f"{check.name}: its deployment approvals could not be read ({exc})")
            return None
