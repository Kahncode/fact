"""
A planning session's commit (`docs/spec/08-planning.md`, Proposal and commit): the one time it writes anything.

Until it, a planning run's spec work lives on its work branch (`fact/<safe key>`, pushed at checkpoints) and its
proposal on the run (the `proposal` output). **Commit plan** is one operation, in order:

1. **Land** (`land_plan`, a workspace activity, stage `land`): each clone commits what it holds and merges its
   default branch into the work branch; the net change is checked against the planning paths
   (`RunInput.planning_paths`, `planning.direct_paths`) and lands as one commit on top of the default branch, and the
   work branch is deleted. A path outside them fails the commit, naming the files, with nothing pushed; a conflict of
   the merge of the default branch into the work branch pushes nothing and stays in the clone for the agent.
2. **Write the tasks** (`apply_proposal`, a control activity): parents first, idempotent by marker; the session's own
   tracker task edited or superseded as the proposal says (`fact.core.proposal.subject_refusal` refuses one that
   leaves it an idea, before anything lands).
3. The tasks become the run's `tasks` output, and the interactive step returns, so the run ends `succeeded`.

A failure in 1 or 2 raises `CommitError`, which the interactive step says in the conversation and leaves the session
open: committing again retries, and a spec already landed lands nothing twice, as tasks already written are found by
their marker. `PlanningSteps` uses the run's `input`, `workspace`, `activity`, `next_attempt`, `raise_if_stopped`,
`pushed_heads` and `lifecycle`.
"""

from temporalio import workflow
from temporalio.exceptions import ActivityError

with workflow.unsafe.imports_passed_through():
    from fact.core.activity_contract import (
        APPLY_PROPOSAL,
        LAND_PLAN,
        ApplyProposalInput,
        ApplyResult,
        LandPlanInput,
        LandPlanResult,
    )
    from fact.core.proposal import Proposal, subject_refusal
    from fact.sdk.component import Component

LAND_STAGE = "land"  # recorded by the `land_plan` activity


class CommitError(Exception):
    """A commit that did not finish: said in the conversation, the session left open. `conflict`: the agent's to fix."""

    def __init__(self, message: str, *, conflict: bool = False) -> None:
        super().__init__(message)
        self.conflict = conflict


class PlanningSteps(Component):
    async def commit(self, proposal: Proposal) -> ApplyResult:
        """Land the spec, then write the tasks (module docstring); `CommitError` when either does not finish."""
        task_key = self.run.input.task.key
        if (problem := subject_refusal(proposal, task_key)) is not None:
            raise CommitError(problem)
        await self.land()
        try:
            return await self.write(proposal, task_key=task_key)
        except ActivityError as exc:
            self.run.raise_if_stopped()
            msg = f"the spec landed, but the tasks were not written: {exc.cause or exc}. Commit again to retry."
            raise CommitError(msg) from exc

    async def land(self) -> LandPlanResult:
        """Land every clone's work branch on its default branch, in the run's workspace (prepared again if released)."""
        run = self.run
        handle = await run.workspace()
        spec = LandPlanInput(
            run_id=run.input.run_id,
            handle=handle,
            repos=list(run.input.repos),
            planning_paths=list(run.input.planning_paths),
            attempt=run.next_attempt(LAND_STAGE),
            task_key=run.input.task.key,
        )
        try:
            result = await run.activity(LAND_PLAN, spec, LandPlanResult)
        except ActivityError as exc:
            run.raise_if_stopped()
            msg = f"the spec did not land: {exc.cause or exc}. Commit again to retry."
            raise CommitError(msg) from exc
        run.pushed_heads.update(result.landed.values())
        run.pushed.update(result.landed)
        if result.problem is not None:
            msg = f"the commit stopped: {result.problem}"
            raise CommitError(msg, conflict=bool(result.conflict))
        return result

    async def write(self, proposal: Proposal, *, notify: bool = False, task_key: str | None = None) -> ApplyResult:
        """
        Write `proposal` through the task source and record what it wrote: the run's `tasks` output and its step's.

        `task_key`: the planning session's own task, which a proposal superseding it closes (`ApplyProposalInput`).
        """
        run = self.run
        spec = ApplyProposalInput(
            run_id=run.input.run_id, project=run.input.project, proposal=proposal, notify=notify, task_key=task_key
        )
        result = await run.activity(APPLY_PROPOSAL, spec, ApplyResult)
        superseded = [result.superseded] if result.superseded else []
        await run.lifecycle.record_tasks(result.created, [*result.edited, *superseded])
        await run.lifecycle.record_step_tasks(list(result.created.values()), [*result.edited, *superseded])
        return result
