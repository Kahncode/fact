"""
Stopping a run, a component of the run: a person cancels the workflow (Stop on the run page) to restart its task.

The run ends `stopped`: the step it interrupted checkpoints first (`fact.sdk.checkpoints`), so every commit is on the
remote branch; then it writes a handoff note to the artifact store (the last stage reached, each agent step's summary,
the PR links, the last commit pushed in each repository, named as unfinished work when it is a step's WIP commit,
`fact.sdk.checkpoints`) and tears its workspace down so the task branch is free; then it ends like any run
(`fact.sdk.lifecycle`): it records the outcome, so a run shown `stopped` already has its note, tells the task's source,
notifies, and comments the run's cost on its PRs last. Every other end writes the same note, worded by its outcome
(`end_run`, through `write_note`), so the next run knows how any last run ended, not only a stopped one. The remote branch and the PRs stay: the next run of the task
starts from that branch, reuses the open PRs and gets the note in its sessions' task block.

`StopSteps` uses the run's `input`, `prs`, `pushed`, `checkpoints.wip`, `outputs`, `human.position`, `activity`, `teardown` and `lifecycle.end_run`.
"""

from typing import TYPE_CHECKING

from temporalio import workflow
from temporalio.exceptions import ActivityError

with workflow.unsafe.imports_passed_through():
    from fact.core.activity_contract import WRITE_HANDOFF
    from fact.core.activity_inputs import HandoffInput, HandoffStep
    from fact.core.enums import RunOutcome
    from fact.core.types import RunResult, StepResult
    from fact.sdk.component import Component

if TYPE_CHECKING:
    from fact.sdk.run import Run


class StopSteps(Component):
    def __init__(self, run: Run) -> None:
        super().__init__(run)
        self._agent_steps: list[HandoffStep] = []
        self.noted = False  # the run's handoff note was written (or tried): the lifecycle writes it at most once

    def note_agent_step(self, stage_id: str, attempt: int, result: StepResult) -> None:
        self._agent_steps.append(
            HandoffStep(stage_id=stage_id, attempt=attempt, outcome=result.outcome, summary=result.summary)
        )

    async def write_note(self, outcome: RunOutcome, summary: str) -> None:
        """
        Write the run's handoff note: how it ended and why, the last stage, PRs, pushed commits, agent step summaries.

        Best effort: a note that fails to write is logged and never changes the run's end. Written once per run: the
        stop path writes it before its end, and the lifecycle then (`end_run`) writes no second one.
        """
        if self.noted or self.run.input.dry:  # a dry run leaves no note: the task's next run is not its own
            return
        self.noted = True
        run = self.run
        stage_id, attempt = run.human.position()
        note = HandoffInput(
            run_id=run.input.run_id,
            task=run.input.task,
            outcome=outcome,
            summary=summary,
            stage_id=stage_id,
            attempt=attempt,
            steps=list(self._agent_steps),
            prs=list(run.prs),
            pushed=dict(run.pushed),
            wip=dict(run.checkpoints.wip),
        )
        try:
            await run.activity(WRITE_HANDOFF, note, str)
        except ActivityError as exc:
            workflow.logger.warning("handoff note failed for run %s: %s", run.input.run_id, exc.cause or exc)

    async def stop(self) -> RunResult:
        """End the stopped run: handoff note, teardown, then the `stopped` end; every step is best effort."""
        reason = workflow.cancellation_reason() or ""
        result = await self.wind_down(reason)
        return await self.run.lifecycle.end_run(result, detail=reason)  # and the cost comment, if a PR was opened

    async def wind_down(self, reason: str) -> RunResult:
        """
        Write the handoff note and tear the workspace down; return the `stopped` end, which the caller records.

        A stop calls it, and so does a planning run that ends itself, idle or paused (`fact.sdk.interactive`).
        """
        run = self.run
        run.stopping = True
        workflow.logger.info("run %s stopped: %s", run.input.run_id, reason or "no reason given")
        # with the interrupted step's checkpoint in `pushed`, which ran before the stop got here
        await self.write_note(RunOutcome.STOPPED, reason)
        if not run.github_runner.enabled:  # a `github` pool's job is cancelled at the end instead (`end_run`)
            await run.teardown()
        summary = f"stopped: {reason}" if reason else "stopped"
        return RunResult(outcome=RunOutcome.STOPPED, prs=run.prs, summary=summary, outputs=list(run.outputs.values()))
