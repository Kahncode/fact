"""The project's `chat` workflow on results (a comparison's, an experiment's, a benchmark task's), on fake activities."""

import pytest
from fact.core.activity_contract import WRITE_RESULTS
from fact.core.conversation import MessageSource
from fact.core.enums import RunOutcome
from fact.core.gates import SEND_MESSAGE, SessionAction, SessionActionType
from fact.core.git_inputs import CheckpointResult
from fact.core.results_files import WriteResultsInput, WrittenResults
from fact.core.step_inputs import AgentStepInput
from fact.core.types import RunInput, StepResult, Task
from plan_env import Chat, _act, _start, _waiting
from standard_fakes import FakeActivities
from standard_harness import workers
from standard_inputs import REPO, run_input
from temporal_env import terminate_if_running, time_skipping_env
from temporalio import activity
from temporalio.client import WorkflowUpdateFailedError
from test_chat_fact_change import FACT_PR, FactPlanner

SHIP = "Ship variant `short`: make it the default in `.fact/`."  # what the click tells the agent
ENDING = {"ending": {"name": "ship", "text": "It wins on every task.", "variants": ["short"]}}


class ResultsPlanner(FactPlanner):
    """The planner's world, noting in `order` when the results' files are written beside the agent's turns."""

    @activity.defn(name=WRITE_RESULTS)
    async def write_results(self, spec: WriteResultsInput) -> WrittenResults:
        assert spec.handle.repos  # the workspace is prepared
        self.order.append("results")
        return WrittenResults()

    @activity.defn(name="agent_step")
    async def agent_step(self, spec: AgentStepInput) -> StepResult:
        self.order.append("turn")
        return await FactPlanner.agent_step(self, spec)

    def real(self) -> list:
        return [*super().real(), self.write_results]


def _input() -> RunInput:
    name = "results-comparison.12.1"
    task = Task(key=f"fact:acme/{name}", id=name, title="short against default", body="")
    return run_input().model_copy(update={"project": "acme", "task": task, "opening_context": "# Comparison 12"})


async def test_an_ending_taken_changes_fact_in_the_same_chat_and_its_commit_opens_the_pr() -> None:
    changed = {"reply": "Shipped.", "output": {"fact_pr": FACT_PR}, "plan_complete": True}
    planner = ResultsPlanner([{"reply": "Ship it.", "output": ENDING, "plan_complete": False}, changed])
    fakes = FakeActivities()
    fakes.checkpoints = [CheckpointResult(recorded=True), CheckpointResult(recorded=True, fact_tree="t1")]
    env = await time_skipping_env()
    async with workers(env.client, fakes, Chat, real=planner.real()):
        handle = await _start(env, _input(), "run-results-chat")
        try:
            proposed = await _waiting(handle, 1)
            with pytest.raises(WorkflowUpdateFailedError):  # an ending proposed is nothing to commit
                await _act(handle, SessionActionType.COMMIT)
            taken = SessionAction(action=SessionActionType.SEND, text=SHIP, label="Ship", author="ada")
            await handle.execute_update(SEND_MESSAGE, taken)
            assert (await _waiting(handle, 2)).can_commit
            await _act(handle, SessionActionType.COMMIT)
            result = await handle.result()
        finally:
            await terminate_if_running(handle)

    assert (proposed.output or {})["ending"]["name"] == "ship"
    assert planner.order == ["results", "turn", "turn", "fact_pr"]  # the files before the first turn, once
    assert planner.turns[1].context == SHIP
    said = [m for m in planner.messages if m.source == MessageSource.ENDING]
    assert [m.body for m in said] == ["Ship"]  # the button's name, never what fact told the agent
    assert SHIP not in [m.body for m in planner.messages]
    assert (planner.change_sets[0].title, planner.change_sets[0].repo) == (FACT_PR["title"], REPO)
    assert result.outcome == RunOutcome.SUCCEEDED
