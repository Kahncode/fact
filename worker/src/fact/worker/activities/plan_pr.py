"""
The PR half of a planning session's commit (`docs/spec/planning-sessions.md`, The planner), in the control zone.

`land_plan` (`fact.worker.activities.land_plan`) merged the default branch into each work branch and pushed it; here
the work reaches the default branch, only through a PR, whatever the workspace's git said:

- `open_plan_pr` (stage `plan_pr`) opens the work branch's PR, or reuses the session's open one, waits until GitHub shows
  it at the head `land_plan` pushed, and checks GitHub's list of its files (a rename as its two paths) against the
  planning paths: a path outside them refuses it (`outside`, said in `problem`), and nothing is merged.
- `merge_plan_pr` (stage `merge_plan`) is polled by the workflow, a webhook about the PR cutting its timer short:
  it squash-merges the PR as one commit (the proposal's subject and body) as soon as GitHub's own rules allow it
  (`fact.worker.plan_merge`), at the head its files were checked at (`sha`, so a push in between is refused by GitHub),
  then deletes the work branch. Where nothing is required it merges at once, whatever check still runs. A PR behind
  its base says so (`behind`), and the workflow merges the default branch in again; a required check that failed, a
  merge GitHub refuses or a wait past its time is `problem`, saying why. An already merged PR counts as merged, so
  committing again after a later failure is safe.
"""

import asyncio
from typing import Any

import httpx
from fact.core.activity_contract import MERGE_PLAN_PR, OPEN_PLAN_PR
from fact.core.enums import StepExecutor, StepOutcome
from fact.core.github import GitHubAccess, GitHubError, GitHubNotFoundError
from fact.core.plan_inputs import MergePlanPRInput, MergePlanPRResult, OpenPlanPRInput, OpenPlanPRResult
from fact.core.project_config import planning_path_allowed
from fact.core.types import PRRef
from fact.worker.plan_merge import merge_verdict
from fact.worker.pull_requests import PRFilesError, open_or_update_pr, pr_files, repo_info
from fact.worker.reporting import StepContext, StepReporter
from temporalio import activity
from temporalio.exceptions import ApplicationError

PLAN_PR_STAGE = "plan_pr"
MERGE_PLAN_STAGE = "merge_plan"
PERMANENT_STATUSES = frozenset({401, 404, 422})  # bad credentials, App or branch missing, PR rejected
HEAD_TRIES = 5  # GitHub moves an open PR's head to a new push in the background: read it again meanwhile
NO_APP = "GitHub App not configured: set FACT_GITHUB_APP_ID and FACT_GITHUB_APP_PRIVATE_KEY_PATH"


def _non_retryable(message: str) -> ApplicationError:
    return ApplicationError(message, non_retryable=True)


class PlanPRActivities:
    """Control zone only: holds the GitHub App."""

    def __init__(self, github: GitHubAccess | None, reporter: StepReporter, head_delay_s: float = 2.0) -> None:
        self._github = github
        self._reporter = reporter
        self._delay_s = head_delay_s

    def _app(self) -> GitHubAccess:
        if self._github is None:
            raise _non_retryable(NO_APP)
        return self._github

    @activity.defn(name=OPEN_PLAN_PR)
    async def open_plan_pr(self, spec: OpenPlanPRInput) -> OpenPlanPRResult:
        """Open or reuse the work branch's PR and check its files from GitHub against the planning paths."""
        inputs = {"branch": spec.branch, "head_sha": spec.head_sha, "planning_paths": spec.planning_paths}
        async with self._reporter.step(
            spec.run_id, PLAN_PR_STAGE, StepExecutor.GITHUB, spec.attempt, inputs=inputs
        ) as step:
            try:
                result = await self._open(spec, step)
            except GitHubError as exc:
                if exc.status_code in PERMANENT_STATUSES:
                    raise _non_retryable(str(exc)) from exc
                raise
            outputs: dict[str, Any] = {"prs": [result.pr.model_dump()] if result.pr else [], "outside": result.outside}
            if result.problem is not None:
                step.log(result.problem)
                step.finish(StepOutcome.FAILED_ERROR, result.problem, outputs=outputs)
            else:
                assert result.pr is not None  # noqa: S101 - `_open` returns a PR or a problem
                step.finish(StepOutcome.PASSED, f"{result.pr.url}: every file under the planning paths", outputs)
        return result

    async def _open(self, spec: OpenPlanPRInput, step: StepContext) -> OpenPlanPRResult:
        github = self._app()
        token = await github.installation_token(spec.repo)
        async with github.api_client(token.token) as client:
            repo = await repo_info(client, spec.repo)
            if spec.branch == repo.default_branch:
                msg = f"refusing a PR from {spec.branch!r}: it is the repository's default branch"
                raise _non_retryable(msg)
            opened = await open_or_update_pr(client, repo, branch=spec.branch, title=spec.title, body=spec.body)
            step.log(f"{'opened' if opened.created else 'reusing'} PR #{opened.number}: {opened.url}")
            pr = PRRef(repo=spec.repo, number=opened.number, url=opened.url, head_sha=spec.head_sha)
            if (moved := await self._head_moved(client, pr)) is not None:
                return OpenPlanPRResult(pr=pr, problem=moved)
            try:
                files = await pr_files(client, spec.repo, pr.number)
            except PRFilesError as exc:
                return OpenPlanPRResult(pr=pr, problem=f"{exc}: nothing was merged")
            if (moved := await self._head_moved(client, pr, tries=1)) is not None:  # the list must be of that head
                return OpenPlanPRResult(pr=pr, problem=moved)
        paths = [path for f in files for path in f.paths]
        for path in paths:
            step.log(path)
        if not paths:
            return OpenPlanPRResult(pr=pr, problem=f"GitHub lists no file changed in {pr.url}: nothing to merge")
        outside = sorted({p for p in paths if not planning_path_allowed(p, spec.planning_paths)})
        if outside:
            allowed = ", ".join(spec.planning_paths) or "none"
            problem = (
                f"the plan changes files outside the planning paths ({allowed}), nothing was merged: "
                f"{spec.repo}: {', '.join(outside)}"
            )
            return OpenPlanPRResult(pr=pr, outside=outside, problem=problem)
        return OpenPlanPRResult(pr=pr)

    async def _head_moved(self, client: httpx.AsyncClient, pr: PRRef, tries: int = HEAD_TRIES) -> str | None:
        """None once GitHub shows the PR at `pr.head_sha`; else what it shows, after `tries` reads."""
        head = None
        for i in range(tries):
            head = ((await client.get(f"/repos/{pr.repo}/pulls/{pr.number}")).json().get("head") or {}).get("sha")
            if head == pr.head_sha:
                return None
            if i + 1 < tries:
                await asyncio.sleep(self._delay_s)
        return f"{pr.url} is at {head}, not at {pr.head_sha} fact pushed: the work branch moved on, nothing was merged"

    @activity.defn(name=MERGE_PLAN_PR)
    async def merge_plan_pr(self, spec: MergePlanPRInput) -> MergePlanPRResult:
        """
        One poll of the plan's merge: squash-merge it once GitHub's rules allow it, then delete its branch.

        The first poll shows the step running; the poll that ends the wait (merged, behind, failed, or past
        `timeout_s`) reports it from the wait's start. A poll that waits reports nothing: the workflow polls again.
        """
        pr = spec.pr
        if spec.poll == 1 and spec.started_at is not None:
            await self._reporter.open_step(
                spec.run_id, MERGE_PLAN_STAGE, StepExecutor.GITHUB, spec.attempt, spec.started_at
            )
        github = self._app()
        try:
            token = await github.installation_token(pr.repo)
            async with github.api_client(token.token) as client:
                result = await self._poll(client, spec)
                if result.waiting is not None and spec.waited_s < spec.timeout_s:
                    return result
                if result.merged is not None:
                    await self._delete_branch(client, pr.repo, spec.branch)
        except GitHubError as exc:
            if exc.status_code in PERMANENT_STATUSES:
                raise _non_retryable(str(exc)) from exc
            raise
        if result.waiting is not None:  # past the time: nothing merged
            minutes = round(spec.timeout_s / 60)
            result = MergePlanPRResult(problem=f"{pr.url} could not merge within {minutes} min: {result.waiting}")
        await self._report(spec, result)
        return result

    async def _poll(self, client: httpx.AsyncClient, spec: MergePlanPRInput) -> MergePlanPRResult:
        pr = spec.pr
        current = (await client.get(f"/repos/{pr.repo}/pulls/{pr.number}")).json()
        if current.get("merged"):
            return MergePlanPRResult(merged=str(current.get("merge_commit_sha") or ""))
        return await merge_verdict(client, spec, current, self._delay_s)

    async def _report(self, spec: MergePlanPRInput, result: MergePlanPRResult) -> None:
        """Report the wait and the merge as one step, from the wait's start."""
        pr = spec.pr
        inputs = {"pr": pr.url, "head_sha": pr.head_sha, "title": spec.title}
        async with self._reporter.step(
            spec.run_id, MERGE_PLAN_STAGE, StepExecutor.GITHUB, spec.attempt, started_at=spec.started_at, inputs=inputs
        ) as step:
            step.log(f"waited {spec.waited_s:.0f}s for {pr.url} to merge at {pr.head_sha}, {spec.poll} polls")
            if result.merged is not None:
                step.log(f"squash-merged as {spec.title!r}; deleted {spec.branch}")
                summary = f"merged {pr.url} as {result.merged[:12]}"
                step.finish(StepOutcome.PASSED, summary, outputs={"merged": result.merged})
            elif result.behind:
                summary = f"{pr.url} is behind its base or conflicts with it: the default branch is merged in again"
                step.log(summary)
                step.finish(StepOutcome.PASSED, summary, outputs={"behind": True})
            else:
                problem = result.problem or "not merged"
                step.log(problem)
                step.finish(StepOutcome.FAILED_ERROR, problem, outputs={"pr": pr.url})

    @staticmethod
    async def _delete_branch(client: httpx.AsyncClient, repo: str, branch: str) -> None:
        """Delete the merged work branch; one GitHub deleted on merge already is fine."""
        try:
            await client.delete(f"/repos/{repo}/git/refs/heads/{branch}")
        except GitHubNotFoundError:
            return
        except GitHubError as exc:
            if exc.status_code == httpx.codes.UNPROCESSABLE_ENTITY:  # "Reference does not exist"
                return
            raise
