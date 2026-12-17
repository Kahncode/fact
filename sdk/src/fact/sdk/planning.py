"""
A planning session's commit (`docs/spec/planning-sessions.md`, Proposal and commit): the one time it writes anything.

Until it, a planning run's spec work lives on its work branch (`fact/<safe key>`, pushed at checkpoints) and its
proposal on the run (the `proposal` output). **Commit plan** is one operation, in order:

1. **Land** the spec through a PR per repository whose work adds something, like any change:
   - `land_plan` (a workspace activity, stage `land`): each clone commits what it holds, merges its default branch into
     the work branch and pushes it, fast-forward only; a conflict pushes nothing and stays in the clone for the agent.
   - `open_plan_pr` (control, stage `plan_pr`): opens the work branch's PR, or reuses the session's open one, and
     checks GitHub's list of its files against the planning paths (`RunInput.planning_paths`,
     `planning.direct_paths`), never the workspace's git. A path outside them fails the commit, naming the files, and
     nothing is merged: every PR is checked before any merges.
   - the required checks (`wait_for_ci`, stage `plan_ci`; a docs-only change runs none), then `merge_plan_pr`
     (control, stage `merge_plan`): a squash merge as one commit, the proposal's `commit_title` (else
     `docs: plan <task key>`), only at the head checked, and the work branch deleted. A merge GitHub
     refuses fails the commit, saying why.
2. **Write the tasks** (`apply_proposal`, a control activity): parents first, idempotent by marker; the session's own
   tracker task edited or superseded as the proposal says (`fact.core.proposal.subject_refusal` refuses one that
   leaves it an idea, before anything lands).
3. The tasks become the run's `tasks` output, and the interactive step returns, so the run ends `succeeded`.

Before 1, the commit refuses a proposal that edits a task a run has started, or supersedes one whose run is still
open (`fact.core.started_tasks`): `read_started_tasks` (control) reads fact's own runs on those tasks, and nothing
lands. `apply_proposal` checks again before its first write, since a task may start while the spec lands; refused
then, it writes nothing, and committing again once the edits are removed writes the rest. The component keeps when
the run first began writing tasks (`writing_since`, workflow state, so it survives a worker restart) and both checks
ignore a run created since, which the commit's own writes may have started: a write that failed halfway is finished
by the retry or the next commit rather than refused. A refused write wrote nothing, so it forgets that time.

fact never pushes a default branch: it changes only through the PR, so it can carry a ruleset no installation token
bypasses (`docs/spec/security.md`, Security strategy). A failure in 1 or 2 raises `CommitError`, which
the interactive step says in the conversation and leaves the session open: committing again retries, a spec already
merged adds nothing (so no PR is opened again), and tasks already written are found by their marker. `PlanningSteps`
uses the run's `input`, `workspace`, `activity`, `next_attempt`, `raise_if_stopped`, `pushed_heads`, `pushed` and
`pull_requests.wait_for_ci`, and `lifecycle`.

An editing session commits differently (AI edit, `open_pr`): its work branch becomes a PR that a person reviews and
merges on GitHub. fact checks nothing on it and never merges it; the run ends `succeeded` with its change set `open`.
It uses the run's `checkpoints` and `pull_requests` too.
"""

from datetime import datetime
from typing import TYPE_CHECKING

from temporalio import workflow
from temporalio.exceptions import ActivityError, ApplicationError

with workflow.unsafe.imports_passed_through():
    from fact.core.activity_contract import (
        APPLY_PROPOSAL,
        LAND_PLAN,
        MERGE_PLAN_PR,
        OPEN_PLAN_PR,
        READ_STARTED_TASKS,
    )
    from fact.core.change_set_inputs import PRDescription
    from fact.core.enums import StepOutcome
    from fact.core.plan_inputs import (
        LandPlanInput,
        LandPlanResult,
        MergePlanPRInput,
        MergePlanPRResult,
        OpenPlanPRInput,
        OpenPlanPRResult,
    )
    from fact.core.proposal import ApplyProposalInput, ApplyResult, Proposal, subject_refusal
    from fact.core.started_tasks import (
        STARTED_TASK_ERROR,
        StartedTasks,
        StartedTasksInput,
        checked_keys,
        started_refusal,
    )
    from fact.core.types import PRRef
    from fact.sdk.component import Component

if TYPE_CHECKING:
    from fact.sdk.run import Run

LAND_STAGE = "land"  # recorded by the `land_plan` activity
PLAN_PR_STAGE = "plan_pr"  # recorded by `open_plan_pr`
PLAN_CI_STAGE = "plan_ci"  # the wait for the planning PR's checks
MERGE_PLAN_STAGE = "merge_plan"  # recorded by `merge_plan_pr`


class CommitError(Exception):
    """A commit that did not finish: said in the conversation, the session left open. `conflict`: the agent's to fix."""

    def __init__(self, message: str, *, conflict: bool = False) -> None:
        super().__init__(message)
        self.conflict = conflict


class PlanningSteps(Component):
    def __init__(self, run: Run) -> None:
        super().__init__(run)
        self.writing_since: datetime | None = None  # when the run first began writing tasks (module docstring)

    async def open_pr(self, description: PRDescription) -> str:
        """
        Open a session's work branch as a PR (AI edit's Open PR): checkpoint, push, open it; never merge it.

        The checkpoint pushes what the clones hold; `pull_requests.push` pushes the work branch again, opens its PR with
        `description` (or updates the one open already: a later session on the same branch) and records the change
        set `open`. Nothing on GitHub is checked or waited on: a person reviews the PR. A checkpoint that pushed
        nothing new for a reason (a conflict, a path outside the limit) or a push or PR GitHub refuses raises
        `CommitError`, and the session stays open. Returns what to tell the person.
        """
        run = self.run
        checkpoints = run.checkpoints
        if not await checkpoints.checkpoint() and (problem := checkpoints.conflict or checkpoints.refused):
            msg = f"the work branch was not pushed: {problem}"
            raise CommitError(msg, conflict=checkpoints.conflict is not None)
        try:
            prs = await run.pull_requests.push(description)
        except ActivityError as exc:
            run.raise_if_stopped()
            msg = f"the PR was not opened: {exc.cause or exc}. Open PR again to retry."
            raise CommitError(msg) from exc
        links = ", ".join(pr.url for pr in prs)
        return f"Opened the PR: {links}. Review and merge it on GitHub; fact never merges it."

    async def commit(self, proposal: Proposal) -> ApplyResult:
        """Land the spec, then write the tasks (module docstring); `CommitError` when either does not finish."""
        task_key = self.run.input.task.key
        if (problem := subject_refusal(proposal, task_key)) is not None:
            raise CommitError(problem)
        await self._refuse_started(proposal, task_key)
        await self.land(proposal.commit_title)
        try:
            return await self.write(proposal, task_key=task_key)
        except ActivityError as exc:
            self.run.raise_if_stopped()
            if _started_refusal(exc):
                msg = f"the spec landed, but no task was written: {exc.cause.message} Then commit again to write the rest."
            else:
                msg = f"the spec landed, but the tasks were not written: {exc.cause or exc}. Commit again to retry."
            raise CommitError(msg) from exc

    async def _refuse_started(self, proposal: Proposal, task_key: str) -> None:
        """Refuse, before anything lands, a proposal editing a started task or superseding one whose run is open."""
        run = self.run
        keys = checked_keys(proposal, task_key)
        if not keys:
            return
        spec = StartedTasksInput(run_id=run.input.run_id, project=run.input.project, keys=keys)
        try:
            started = await run.activity(READ_STARTED_TASKS, spec, StartedTasks)
        except ActivityError as exc:
            run.raise_if_stopped()
            msg = f"which tasks a run has started could not be read, nothing landed: {exc.cause or exc}. Commit again."
            raise CommitError(msg) from exc
        problem = started_refusal(proposal, task_key, started, run.input.run_id, self.writing_since)
        if problem is not None:
            msg = f"nothing landed: {problem}"
            raise CommitError(msg)

    async def land(self, commit_title: str | None = None) -> list[PRRef]:
        """Land every work branch through its PR, squash-merged as `commit_title`; return the PRs merged."""
        pushed = await self._push()
        task_key = self.run.input.task.key
        title = commit_title or (f"docs: plan {task_key}" if task_key else "docs: plan")
        opened = [await self._open(repo, head, pushed.branches[repo], title) for repo, head in pushed.pushed.items()]
        if problems := [o.problem for o in opened if o.problem is not None]:
            msg = f"the commit stopped: {'; '.join(problems)}"
            raise CommitError(msg)
        prs = [o.pr for o in opened if o.pr is not None]
        for pr in prs:
            checks = await self.run.pull_requests.wait_for_ci(pr, PLAN_CI_STAGE)
            if checks.outcome != StepOutcome.PASSED:
                msg = (
                    f"the checks did not pass on {pr.url}, nothing was merged: {checks.summary}. Commit again to retry."
                )
                raise CommitError(msg)
        for pr in prs:
            await self._merge(pr, pushed.branches[pr.repo], title)
        return prs

    async def _push(self) -> LandPlanResult:
        """Merge the default branch into every work branch and push it, in the run's workspace (prepared again if released)."""
        run = self.run
        handle = await run.workspace()
        spec = LandPlanInput(
            run_id=run.input.run_id, handle=handle, repos=list(run.input.repos), attempt=run.next_attempt(LAND_STAGE)
        )
        try:
            result = await run.activity(LAND_PLAN, spec, LandPlanResult)
        except ActivityError as exc:
            run.raise_if_stopped()
            msg = f"the spec did not land: {exc.cause or exc}. Commit again to retry."
            raise CommitError(msg) from exc
        run.pushed_heads.update(result.pushed.values())
        run.pushed.update(result.pushed)
        if result.problem is not None:
            msg = f"the commit stopped: {result.problem}"
            raise CommitError(msg, conflict=bool(result.conflict))
        return result

    async def _open(self, repo: str, head: str, branch: str, title: str) -> OpenPlanPRResult:
        """Open or reuse the work branch's PR and check its files from GitHub against the planning paths."""
        run = self.run
        task = run.input.task
        body = f"The spec and backlog changes of the planning session on {task.key}: {task.title}."
        if run.input.run_url:
            body += f"\n\nPlanning run: {run.input.run_url}"
        spec = OpenPlanPRInput(
            run_id=run.input.run_id,
            repo=repo,
            branch=branch,
            head_sha=head,
            title=title,
            body=body,
            planning_paths=list(run.input.planning_paths),
            attempt=run.next_attempt(PLAN_PR_STAGE),
        )
        try:
            return await run.activity(OPEN_PLAN_PR, spec, OpenPlanPRResult)
        except ActivityError as exc:
            run.raise_if_stopped()
            msg = f"the plan's PR was not opened in {repo}: {exc.cause or exc}. Commit again to retry."
            raise CommitError(msg) from exc

    async def _merge(self, pr: PRRef, branch: str, title: str) -> None:
        """Squash-merge the checked PR as one commit; `CommitError` saying why GitHub refused it."""
        run = self.run
        spec = MergePlanPRInput(
            run_id=run.input.run_id, pr=pr, branch=branch, title=title, attempt=run.next_attempt(MERGE_PLAN_STAGE)
        )
        try:
            merged = await run.activity(MERGE_PLAN_PR, spec, MergePlanPRResult)
        except ActivityError as exc:
            run.raise_if_stopped()
            msg = f"the plan's PR {pr.url} was not merged: {exc.cause or exc}. Commit again to retry."
            raise CommitError(msg) from exc
        if merged.problem is not None:
            msg = f"the commit stopped: {merged.problem}. Commit again to retry."
            raise CommitError(msg)

    async def write(self, proposal: Proposal, *, notify: bool = False, task_key: str | None = None) -> ApplyResult:
        """
        Write `proposal` through the task source and record what it wrote: the run's `tasks` output and its step's.

        `task_key`: the planning session's own task, which a proposal superseding it closes (`ApplyProposalInput`).
        """
        run = self.run
        if run.input.dry:  # writes no task: the proposal stays recorded on its step (`fact.sdk.dry_runs`)
            return ApplyResult()
        fresh = self.writing_since is None
        if fresh:
            self.writing_since = workflow.now()
        spec = ApplyProposalInput(
            run_id=run.input.run_id,
            project=run.input.project,
            proposal=proposal,
            notify=notify,
            task_key=task_key,
            writing_since=self.writing_since,
        )
        try:
            result = await run.activity(APPLY_PROPOSAL, spec, ApplyResult)
        except ActivityError as exc:
            if fresh and _started_refusal(exc):  # it wrote nothing: nothing of this run started since
                self.writing_since = None
            raise
        superseded = [result.superseded] if result.superseded else []
        await run.lifecycle.record_tasks(result.created, [*result.edited, *superseded])
        await run.lifecycle.record_step_tasks(list(result.created.values()), [*result.edited, *superseded])
        return result


def _started_refusal(exc: ActivityError) -> bool:
    """Say whether Apply refused the proposal for a started task (`started_refusal`), writing nothing."""
    return isinstance(exc.cause, ApplicationError) and exc.cause.type == STARTED_TASK_ERROR
