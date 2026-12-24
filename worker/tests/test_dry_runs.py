"""
Dry runs (`fact.sdk.dry_runs`): any workflow from a base SHA, calling no `external` activity, its result kept.

`Standard` on the fakes ends at the change set, a gate ends it `needs_human`, and an external `Script` runs as its
`dry` says.
"""

from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager
from typing import Any

from dry_workflows import DRY_URL, DryChat, DryScripts
from fact.core.activity_contract import (
    PREPARE_WORKSPACE,
    RECORD_GATE_OPENED,
    RECORD_OUTPUT,
    SCRIPT_STEP,
    STORE_RESULT,
    TEARDOWN_WORKSPACE,
)
from fact.core.activity_specs import ACTIVITY_SPECS
from fact.core.dry_run import (
    BUNDLES_FIELD,
    READY,
    REFUSED_FIELD,
    RESULT_KEY,
    StoredResult,
    StoreResultInput,
    result_key,
)
from fact.core.enums import OutputType, RunOutcome, StepOutcome
from fact.core.step_inputs import ScriptStepInput
from fact.core.types import RunInput, RunResult, StepResult
from standard_env import WORKFLOW_QUEUE
from standard_fakes import FakeActivities
from standard_harness import STANDARD, workers
from standard_inputs import REPO, run_input
from standard_question_fakes import blocked
from temporal_env import time_skipping_env
from temporalio import activity

BASE = "b" * 40
EXTERNAL = {name for name, spec in ACTIVITY_SPECS.items() if spec.external}


def _dry(run_id: str) -> RunInput:
    run = run_input(run_id)
    repos = [repo.model_copy(update={"base_sha": BASE}) for repo in run.repos]
    return run.model_copy(update={"dry": True, "repos": repos})


class _Results:
    """The `store_result` and `script_step` activities, recording what they were asked."""

    def __init__(self, fakes: FakeActivities, refused: dict[str, str] | None = None) -> None:
        self.fakes = fakes
        self.scripts: list[ScriptStepInput] = []
        self.refused = refused or {}  # full name -> the secret found: its bundle not stored

    @activity.defn(name=STORE_RESULT)
    async def store_result(self, spec: StoreResultInput) -> StoredResult:
        self.fakes.calls.append((STORE_RESULT, spec))
        stored = {
            r.full_name: result_key(spec.run_id, r.full_name) for r in spec.repos if r.full_name not in self.refused
        }
        return StoredResult(bundles=stored, refused=self.refused)

    @activity.defn(name=SCRIPT_STEP)
    async def script_step(self, spec: ScriptStepInput) -> StepResult:
        self.fakes.calls.append((SCRIPT_STEP, spec))
        self.scripts.append(spec)
        return StepResult(outcome=StepOutcome.PASSED, outputs={"result": None})


@asynccontextmanager
async def _started(
    fakes: FakeActivities, workflow_id: str, workflow_cls: type, real: Sequence[Any]
) -> AsyncIterator[RunResult]:
    env = await time_skipping_env()
    async with workers(env.client, fakes, workflow_cls, real):
        fakes.client = env.client
        handle = await env.client.start_workflow(
            workflow_cls.run, _dry(workflow_id), id=workflow_id, task_queue=WORKFLOW_QUEUE, result_type=RunResult
        )
        yield await handle.result()


def _called(fakes: FakeActivities) -> set[str]:
    return {name for name, _ in fakes.calls}


async def test_a_dry_standard_ends_at_the_change_set_calling_nothing_external() -> None:
    fakes = FakeActivities()
    results = _Results(fakes)
    async with _started(fakes, "run-dry-standard", STANDARD, [results.store_result]) as result:
        pass

    assert result.outcome == RunOutcome.SUCCEEDED
    assert _called(fakes) & EXTERNAL == set()
    (prepared,) = fakes.of(PREPARE_WORKSPACE)
    assert prepared.dry
    assert [repo.base_sha for repo in prepared.repos] == [BASE]
    (output,) = [o for o in result.outputs if o.key == RESULT_KEY]
    assert (output.output_type, output.state, output.pushed) == (OutputType.RESULT, READY, True)
    assert output.data[BUNDLES_FIELD] == {REPO: result_key("run-dry-standard", REPO)}
    assert output.data["title"]  # the PR's text, ready to open
    recorded = [o.output for o in fakes.of(RECORD_OUTPUT)]
    assert [o.key for o in recorded] == [RESULT_KEY, RESULT_KEY]  # ready, then with its bundles; no change set
    assert len(fakes.of(STORE_RESULT)) == 1
    assert len(fakes.of(TEARDOWN_WORKSPACE)) == 1  # its result kept, nothing stays on disk


async def test_a_result_holding_a_held_secret_ends_the_dry_run_needing_a_human() -> None:
    fakes = FakeActivities()
    found = "a secret fact holds: commit 0123456789ab, key.txt, line 1: Claude Code OAuth token"
    results = _Results(fakes, refused={REPO: found})
    async with _started(fakes, "run-dry-secret", STANDARD, [results.store_result]) as result:
        pass

    assert result.outcome == RunOutcome.NEEDS_HUMAN
    assert found in result.summary
    (output,) = [o for o in result.outputs if o.key == RESULT_KEY]
    assert output.pushed is False  # nothing stored: its workspace stays for a person
    assert (output.data[BUNDLES_FIELD], output.data[REFUSED_FIELD]) == ({}, {REPO: found})
    assert fakes.of(TEARDOWN_WORKSPACE) == []
    assert _called(fakes) & EXTERNAL == set()


async def test_a_question_in_a_dry_run_ends_it_needing_a_human() -> None:
    question = "Use the v1 or the v2 widget API?"
    fakes = FakeActivities(implement_script=[blocked(question)], gate_decisions=None)
    results = _Results(fakes)
    async with _started(fakes, "run-dry-question", STANDARD, [results.store_result]) as result:
        pass

    assert result.outcome == RunOutcome.NEEDS_HUMAN
    assert question in result.summary
    assert fakes.of(RECORD_GATE_OPENED) == []
    assert _called(fakes) & EXTERNAL == set()


async def test_external_scripts_run_as_their_dry_says() -> None:
    fakes = FakeActivities()
    results = _Results(fakes)
    async with _started(fakes, "run-dry-scripts", DryScripts, [results.store_result, results.script_step]) as result:
        pass

    assert result.summary == DRY_URL  # `deploy` skipped: its `dry` output returned
    assert [(s.stage_id, s.dry) for s in results.scripts] == [("announce", True), ("lint", False)]


async def test_a_dry_chat_never_takes_its_pools_shared_sandbox() -> None:
    fakes = FakeActivities()
    results = _Results(fakes)
    async with _started(fakes, "run-dry-chat", DryChat, [results.store_result]):
        pass

    (prepared,) = fakes.of(PREPARE_WORKSPACE)
    # the shared sandbox mounts the repository cache, which can hold commits newer than the base
    assert (prepared.dry, prepared.light, prepared.chat) == (True, True, False)


async def test_a_gate_in_a_dry_run_ends_it_needing_a_human() -> None:
    fakes = FakeActivities(test_failures=99)  # the checks run out of fixes and ask at the `needs_human` gate
    results = _Results(fakes)
    async with _started(fakes, "run-dry-gate", STANDARD, [results.store_result]) as result:
        pass

    assert result.outcome == RunOutcome.NEEDS_HUMAN
    assert "needs_human needs a person, and a dry run asks no one" in result.summary
    assert fakes.of(RECORD_GATE_OPENED) == []
    assert _called(fakes) & EXTERNAL == set()
