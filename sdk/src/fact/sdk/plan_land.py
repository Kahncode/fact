"""
Landing a planning session's spec, the first half of its commit (`fact.sdk.planning`): through a PR per repository.

1. `land_plan` (a workspace activity, stage `land`): each clone commits what it holds, merges its default branch into
   the work branch and pushes it, fast-forward only; a conflict pushes nothing and stays in the clone for the agent.
2. `open_plan_pr` (control, stage `plan_pr`): opens the work branch's PR, or reuses the session's open one, and checks
   GitHub's list of its files against the planning paths (`RunInput.planning_paths`, `planning.direct_paths`), never
   the workspace's git. A path outside them fails the commit, naming the files, and nothing is merged: every PR is
   checked before any merges. The PR's title is the proposal's `commit_title`, required once the spec changed (there
   is no default); its body the decisions, the run's link and the tasks (`fact.core.plan_message`).
3. `merge_plan_pr` (control, stage `merge_plan`), polled every `CI_POLL` until it ends: a squash merge as one commit
   (the subject, then the decisions, the PR's link and the tasks) as soon as GitHub's own rules allow it, only at the
   head checked, and the work branch deleted. A webhook about the PR (a check suite, a review, a push) cuts the timer
   short (`fact.sdk.wakes`): the action's `prs` are how the API finds the run. A PR behind its base (or conflicting
   with it) goes back to 1, at most `LAND_ROUNDS` times; a required check that failed or a merge GitHub refuses fails
   the commit, saying why.

Each part is a step of the running action (`fact.sdk.action_steps`): `land`, `open_pr`, `merge`.

With a `.fact/` change in the work branch (`fact_home`), `land_plan` pushes the spec on a branch of its own, without it.
Once that merged, `land_plan` runs again, so the work branch holds the default branch with the spec and changes nothing
but `.fact/`: what its PR then shows.
"""

import itertools
from typing import TYPE_CHECKING

from temporalio import workflow
from temporalio.exceptions import ActivityError

with workflow.unsafe.imports_passed_through():
    from fact.core.activity_contract import LAND_PLAN, MERGE_PLAN_PR, OPEN_PLAN_PR
    from fact.core.gates import wake_target
    from fact.core.plan_inputs import (
        LandPlanInput,
        LandPlanResult,
        MergePlanPRInput,
        MergePlanPRResult,
        OpenPlanPRInput,
        OpenPlanPRResult,
    )
    from fact.core.plan_message import plan_body
    from fact.core.proposal import Proposal
    from fact.core.types import PRRef
    from fact.sdk.commit_error import CommitError
    from fact.sdk.interactive_turns import NO_COMMIT_TITLE
    from fact.sdk.pull_requests import CI_POLL, CI_TIMEOUT

if TYPE_CHECKING:
    from fact.sdk.run import Run

LAND_STAGE = "land"  # recorded by the `land_plan` activity
PLAN_PR_STAGE = "plan_pr"  # recorded by `open_plan_pr`
MERGE_PLAN_STAGE = "merge_plan"  # recorded by `merge_plan_pr`, the wait for GitHub's rules included
LAND_ROUNDS = 3  # a PR still behind its base after merging it in this many times: the default branch keeps moving

COMMIT_STEPS = (
    ("land", "Save the spec"),
    ("open_pr", "Open the PR"),
    ("merge", "Merge once GitHub's rules allow it"),
    ("tasks", "Write the tasks"),
)
NO_SPEC = "the spec has no change: nothing to merge"


class PlanLanding:
    """The landing of one commit: the run, the proposal and its session's task."""

    def __init__(self, run: Run, proposal: Proposal, fact_home: str | None = None) -> None:
        self.run = run
        self.proposal = proposal
        self.fact_home = fact_home  # the home whose `.fact/` the chat may change, left out of the spec
        self.fact_head: str | None = None  # the work branch's head while it still changes `.fact/`, as last pushed

    async def land(self) -> list[PRRef]:
        """Land every work branch through its PR, squash-merged once GitHub allows it; return the PRs merged."""
        actions = self.run.actions
        for _ in range(LAND_ROUNDS):
            async with actions.step("land"):
                pushed = await self._push()
                where = ", ".join(f"{pushed.branches[repo]} in {repo}" for repo in pushed.pushed)
                await actions.done("land", f"pushed {where}" if where else NO_SPEC)
            if not pushed.pushed:
                for step_id in ("open_pr", "merge"):
                    await actions.skip(step_id, NO_SPEC)
                return []
            async with actions.step("open_pr"):
                prs = await self._open_all(pushed)
            async with actions.step("merge"):
                if await self._merge_all(prs, pushed.branches):
                    if pushed.fact_head is not None:
                        await self._push()  # the work branch takes the spec from the default branch
                        self.run.checkpoints.work_files = 0  # it changes `.fact/` alone now
                    return prs
                await actions.skip("merge", "behind the base branch: the default branch is merged in again")
        msg = f"the default branch kept moving: the PR was still behind it after {LAND_ROUNDS} merges. Commit again."
        raise CommitError(msg)

    async def _push(self) -> LandPlanResult:
        """Merge the default branch into every work branch and push it, in the run's workspace (prepared again if released)."""
        run = self.run
        handle = await run.workspace()
        spec = LandPlanInput(
            run_id=run.input.run_id,
            handle=handle,
            repos=list(run.input.repos),
            fact_home=self.fact_home,
            attempt=run.next_attempt(LAND_STAGE),
        )
        try:
            result = await run.activity(LAND_PLAN, spec, LandPlanResult)
        except ActivityError as exc:
            run.raise_if_stopped()
            msg = f"the spec did not land: {exc.cause or exc}. Commit again to retry."
            raise CommitError(msg) from exc
        run.pushed_heads.update(result.pushed.values())
        run.pushed.update(result.pushed)
        self.fact_head = result.fact_head
        if self.fact_home is not None and result.fact_head is not None:  # its work branch, which stays
            run.pushed_heads.add(result.fact_head)
            run.pushed[self.fact_home] = result.fact_head
        if result.problem is not None:
            msg = f"the commit stopped: {result.problem}"
            raise CommitError(msg, conflict=bool(result.conflict))
        return result

    async def _open_all(self, pushed: LandPlanResult) -> list[PRRef]:
        """Open (or reuse) each pushed work branch's PR and check its files; any refusal merges nothing anywhere."""
        title = self.proposal.commit_title
        if title is None:
            raise CommitError(NO_COMMIT_TITLE)
        opened = [await self._open(repo, head, pushed.branches[repo], title) for repo, head in pushed.pushed.items()]
        if problems := [o.problem for o in opened if o.problem is not None]:
            msg = f"the commit stopped: {'; '.join(problems)}"
            raise CommitError(msg)
        prs = [o.pr for o in opened if o.pr is not None]
        await self.run.actions.add_prs(prs)
        numbers = ", ".join(f"#{pr.number}" for pr in prs)
        await self.run.actions.done("open_pr", f"opened {numbers}", url=prs[0].url if prs else None)
        return prs

    async def _open(self, repo: str, head: str, branch: str, title: str) -> OpenPlanPRResult:
        """Open or reuse the work branch's PR and check its files from GitHub against the planning paths."""
        run = self.run
        task = run.input.task
        lead = f"The spec and backlog changes of the planning session on {task.key}: {task.title}."
        links = [f"Planning run: {run.input.run_url}"] if run.input.run_url else []
        spec = OpenPlanPRInput(
            run_id=run.input.run_id,
            repo=repo,
            branch=branch,
            head_sha=head,
            title=title,
            body=f"{lead}\n\n{plan_body(self.proposal, task.key, links)}",
            planning_paths=list(run.input.planning_paths),
            attempt=run.next_attempt(PLAN_PR_STAGE),
        )
        try:
            return await run.activity(OPEN_PLAN_PR, spec, OpenPlanPRResult)
        except ActivityError as exc:
            run.raise_if_stopped()
            msg = f"the plan's PR was not opened in {repo}: {exc.cause or exc}. Commit again to retry."
            raise CommitError(msg) from exc

    async def _merge_all(self, prs: list[PRRef], branches: dict[str, str]) -> bool:
        """Merge each PR once GitHub allows it; False when one is behind its base (none after it merged)."""
        merged = []
        for pr in prs:
            result = await self._merge(pr, branches[pr.repo])
            if result.behind:
                return False
            if result.problem is not None:
                msg = f"the commit stopped: {result.problem}. Commit again to retry."
                raise CommitError(msg)
            merged.append(f"#{pr.number} as {(result.merged or '')[:12]}")
        await self.run.actions.done("merge", f"merged {', '.join(merged)}", url=prs[0].url if prs else None)
        return True

    async def _merge(self, pr: PRRef, branch: str) -> MergePlanPRResult:
        """Poll the PR's merge until it ends, saying meanwhile what it waits on; a webhook about it polls at once."""
        run, proposal = self.run, self.proposal
        attempt, started = run.next_attempt(MERGE_PLAN_STAGE), workflow.now()
        message = plan_body(proposal, run.input.task.key, [pr.url])
        targets = [wake_target(pr.repo, pr.number)]
        for poll in itertools.count(1):
            spec = MergePlanPRInput(
                run_id=run.input.run_id,
                pr=pr,
                branch=branch,
                title=proposal.commit_title or "",
                message=message,
                attempt=attempt,
                poll=poll,
                started_at=started,
                waited_s=(workflow.now() - started).total_seconds(),
                timeout_s=CI_TIMEOUT.total_seconds(),
            )
            mark = run.wakes.mark(targets)  # before the poll, so a wake during it cuts the sleep short
            try:
                result = await run.activity(MERGE_PLAN_PR, spec, MergePlanPRResult)
            except ActivityError as exc:
                run.raise_if_stopped()
                msg = f"the plan's PR {pr.url} was not merged: {exc.cause or exc}. Commit again to retry."
                raise CommitError(msg) from exc
            if result.waiting is None:
                return result
            await run.actions.update("merge", result=f"#{pr.number}: {result.waiting}")
            await run.wakes.sleep(targets, CI_POLL, since=mark)
        raise AssertionError  # unreachable: `itertools.count` never ends
