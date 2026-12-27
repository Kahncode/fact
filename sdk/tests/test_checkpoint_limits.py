"""
`CheckpointSteps.limit_to` and `unlimit`: a read-only limit set inside another (a `converse` in a limited step).

And the WIP commits a writing step's checkpoint makes: their message, which the handoff note names (a failed step's
only), and the warning a passed step that made one gets; and what a writing step changed, recorded on its outputs as
counts alone.
"""

import logging
from typing import Any, cast
from unittest.mock import MagicMock

import pytest
from fact.core.activity_contract import BRANCH_HEADS, WORKTREE_STATES
from fact.core.enums import StepOutcome
from fact.core.git_inputs import CheckpointResult, StepChanges
from fact.core.step_inputs import StepOutcomeInput
from fact.core.types import StepResult, WorkspaceHandle
from fact.sdk.checkpoints import CheckpointSteps, wip_message
from temporalio import workflow

HANDLE = WorkspaceHandle(run_id="run-1", root="/w", task_queue="runner-local-1", repos={"acme/widget": "/w/widget"})


class RunInputStub:
    run_id = "run-1"


class _Run:
    """The run's workspace and activities, as `limit_to` reads them: each read returns a new value."""

    def __init__(self) -> None:
        self.reads = 0
        self.input = RunInputStub()
        self.recorded: list[tuple[str, object]] = []
        self.human = MagicMock()

    def attempts(self, _stage_id: str) -> int:
        return 1

    async def record(self, name: str, spec: object) -> None:
        self.recorded.append((name, spec))

    async def workspace(self) -> WorkspaceHandle:
        return HANDLE

    async def activity(self, name: str, _spec: object, _type: type) -> dict[str, str]:
        self.reads += 1
        return {"acme/widget": {BRANCH_HEADS: "head", WORKTREE_STATES: "tree"}[name] + str(self.reads)}


async def test_a_read_only_limit_inside_a_path_limit_gives_it_back() -> None:
    checkpoints = CheckpointSteps(cast("Any", _Run()))
    await checkpoints.limit_to(("docs/**",))
    await checkpoints.limit_to((), read_only=True)  # an `answer` session for the limited step's question
    inner = checkpoints.limit
    assert inner is not None
    assert (inner.read_only, inner.since, inner.trees) == (True, {"acme/widget": "head2"}, {"acme/widget": "tree3"})
    checkpoints._note_outside({"acme/widget": ["README.md"]})  # noqa: SLF001 - what its checkpoint refused

    assert checkpoints.unlimit() == {"acme/widget": ["README.md"]}
    outer = checkpoints.limit
    assert outer is not None
    assert (outer.paths, outer.read_only, outer.since, outer.trees) == (
        ("docs/**",),
        False,
        {"acme/widget": "head1"},
        {},
    )
    assert checkpoints.unlimit() == {}
    assert checkpoints.limit is None


@pytest.mark.parametrize(
    ("step", "stopped", "message"),
    [
        (StepResult(outcome=StepOutcome.PASSED), False, "wip: implement #2 passed with uncommitted work"),
        (StepResult(outcome=StepOutcome.FAILED_ERROR), False, "wip: implement #2 ended failed_error, uncommitted work"),
        (None, True, "wip: implement #2 ended stopped, uncommitted work"),
        (None, False, "wip: implement #2 ended interrupted, uncommitted work"),
    ],
)
def test_every_step_commits_its_work_named_by_its_outcome(
    step: StepResult | None,
    stopped: bool,  # noqa: FBT001 - a parametrize value
    message: str,
) -> None:
    assert wip_message("implement", 2, step, stopped=stopped) == message


def test_a_later_push_drops_the_wip_commit_it_built_on() -> None:
    checkpoints = CheckpointSteps(cast("Any", _Run()))
    wip = {"a/one": "w1", "a/two": "w2"}
    checkpoints._note_wip(CheckpointResult(pushed=wip, wip=wip), unfinished=True)  # noqa: SLF001
    checkpoints._note_wip(CheckpointResult(pushed={"a/one": "c2"}), unfinished=True)  # noqa: SLF001 - committed on top

    assert checkpoints.wip == {"a/two": "w2"}


def test_a_passed_step_s_wip_commit_is_not_unfinished_work() -> None:
    checkpoints = CheckpointSteps(cast("Any", _Run()))
    checkpoints._note_wip(CheckpointResult(pushed={"a/one": "w1"}, wip={"a/one": "w1"}), unfinished=True)  # noqa: SLF001
    passed = CheckpointResult(pushed={"a/one": "w2"}, wip={"a/one": "w2"})
    checkpoints._note_wip(passed, unfinished=False)  # noqa: SLF001 - the next step passed, leaving files uncommitted

    assert checkpoints.wip == {}  # the handoff note names no unfinished work


async def test_a_passed_step_that_left_work_uncommitted_gets_a_warning_on_its_row() -> None:
    run = _Run()
    checkpoints = CheckpointSteps(cast("Any", run))
    checkpoints.committed = ("acme/widget",)
    passed = StepResult(outcome=StepOutcome.PASSED, step_id="s-1", outputs={"warning": "earlier"})

    recorded = await checkpoints.record_changes(passed)

    warning = recorded.outputs["warning"]
    assert warning.startswith("earlier\nthe step passed but left uncommitted work in acme/widget")
    ((_, spec),) = run.recorded
    assert isinstance(spec, StepOutcomeInput)
    assert (spec.outputs, spec.changes_ref) == ({"warning": warning}, None)
    failed = StepResult(outcome=StepOutcome.FAILED_ERROR)
    assert await checkpoints.record_changes(failed) == failed  # its WIP commit is the handoff note's, no warning
    checkpoints.committed = ()
    clean = StepResult(outcome=StepOutcome.PASSED)
    assert await checkpoints.record_changes(clean) == clean  # a clean tree: no commit, no warning


async def test_a_step_s_changes_go_on_its_outputs_as_counts_and_on_its_row_as_the_artifact() -> None:
    run = _Run()
    checkpoints = CheckpointSteps(cast("Any", run))
    step = StepResult(outcome=StepOutcome.PASSED, step_id="s-1", outputs={"summary": "done"})
    assert await checkpoints.record_changes(step) == step  # nothing changed: nothing recorded
    assert run.recorded == []
    ref = "runs/run-1/implement/1/changes.json"
    checkpoints.changes = StepChanges(files_changed=2, lines_added=5, lines_removed=1, ref=ref)

    recorded = await checkpoints.record_changes(step)

    counts = {"files_changed": 2, "lines_added": 5, "lines_removed": 1}
    assert recorded.outputs == {"summary": "done"} | counts
    ((_, spec),) = run.recorded
    assert isinstance(spec, StepOutcomeInput)
    assert (spec.step_id, spec.outputs, spec.changes_ref, spec.outcome) == (
        "s-1",
        {"summary": "done"} | counts,
        ref,
        None,
    )


async def test_a_step_refused_for_its_paths_keeps_its_row_so_a_later_correction_lands(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(workflow, "logger", logging.getLogger("workflow"))  # Temporal's needs a workflow
    checkpoints = CheckpointSteps(cast("Any", _Run()))
    step = StepResult(outcome=StepOutcome.PASSED, outputs={"summary": "done"}, step_id="s-1")

    refused = await checkpoints.refuse_step("learn", step, {"acme/widget": ["README.md"]}, ("docs/**",))

    assert (refused.outcome, refused.step_id) == (StepOutcome.FAILED_ERROR, "s-1")
