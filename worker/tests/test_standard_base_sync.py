"""
`Standard` merges the base into a resumed branch behind it, and into a PR when GitHub says so.

A resumed branch takes it once set up (and sets up again when the merge changed setup's inputs); a PR only when it conflicts with the base or its merge is refused as out of date.
"""

import pytest
from fact.core.activity_contract import MERGE_CHANGE_SET, NOTIFY, OPEN_CHANGE_SET, SHELL_STEP, SYNC_BASE, WAIT_FOR_CI
from fact.core.activity_inputs import NotifyInput
from fact.core.enums import NotificationType, RunEndCause, RunOutcome, StepOutcome
from fact.core.git_inputs import SyncBaseInput
from fact.core.run_end import RunEnd
from fact.core.types import RunResult
from fact.sdk.base_sync import MAX_RESOLVE_ATTEMPTS
from standard_fakes import FakeActivities
from standard_harness import MAX_BASE_SYNCS, MAX_FIX_ATTEMPTS, agent_sessions, checks, finished, run_standard
from standard_inputs import REPO
from standard_pr_fakes import SyncScript
from standard_results import finished_end

RESOLVE = ("resolve_conflicts", 1, "resolve_conflicts")
CHECKS = 2  # lint and test, one round
TWICE = 2


def _syncs(fakes: FakeActivities) -> list[tuple[int, bool]]:
    specs: list[SyncBaseInput] = fakes.of(SYNC_BASE)
    return [(spec.attempt, spec.verify_only) for spec in specs]


def _resolves(fakes: FakeActivities) -> list[tuple[str, int, str]]:
    return [s for s in agent_sessions(fakes) if s[0] == "resolve_conflicts"]


def _needs_a_person(fakes: FakeActivities, result: RunResult) -> bool:
    """Tell whether the run ended `needs_human` with no gate: the run-end hold asks the person on the task."""
    return result.outcome == RunOutcome.NEEDS_HUMAN and fakes.gates("record_gate_opened") == []


async def test_a_pr_github_can_merge_never_merges_the_base() -> None:
    fakes = FakeActivities(merges=True)
    result, _ = await run_standard(fakes, "run-sync-none")

    assert result.outcome == RunOutcome.SUCCEEDED
    assert fakes.of(SYNC_BASE) == []
    assert len(fakes.of(OPEN_CHANGE_SET)) == 1


async def test_a_conflicting_pr_merges_the_base_pushes_and_waits_for_ci_again() -> None:
    fakes = FakeActivities(merges=True, ci_conflicts=1, sync_script=["merged"])
    result, _ = await run_standard(fakes, "run-sync-ci-conflict")

    assert result.outcome == RunOutcome.SUCCEEDED
    assert _syncs(fakes) == [(1, False)]
    (sync,) = fakes.of(SYNC_BASE)
    assert [r.full_name for r in sync.repos] == [REPO]
    assert _resolves(fakes) == []
    assert len(checks(fakes)) == CHECKS  # a clean merge is left to CI
    assert len(fakes.of(OPEN_CHANGE_SET)) == TWICE
    assert len(fakes.of(WAIT_FOR_CI)) == TWICE
    assert [s for s in agent_sessions(fakes) if s[0] == "fix_ci"] == []


async def test_conflicts_go_to_an_agent_and_the_checks_run_before_the_push() -> None:
    fakes = FakeActivities(merges=True, ci_conflicts=1, sync_script=["conflicted", "up_to_date"])
    result, _ = await run_standard(fakes, "run-sync-ci-resolve")

    assert result.outcome == RunOutcome.SUCCEEDED
    assert _syncs(fakes) == [(1, False), (2, True)]  # the second only checks the agent concluded the merge
    assert _resolves(fakes) == [RESOLVE]
    resolve = next(s for s in fakes.of("agent_step") if s.prompt_name == "resolve_conflicts")
    assert "docs/ARCHITECTURE.md" in resolve.context
    assert len(checks(fakes)) == 2 * CHECKS  # once before the PR, once after the resolution
    names = [n for n, _ in fakes.calls]
    last_check = max(i for i, (_, s) in enumerate(fakes.calls) if s in checks(fakes))
    second_push = [i for i, n in enumerate(names) if n == OPEN_CHANGE_SET][1]
    assert last_check < second_push


async def test_unresolved_conflicts_end_the_run_needing_a_person() -> None:
    fakes = FakeActivities(ci_conflicts=1, sync_script=["conflicted"] * 3, resolve_outcome=StepOutcome.NEEDS_HUMAN)
    result, _ = await run_standard(fakes, "run-sync-stuck")

    assert _needs_a_person(fakes, result)
    assert finished(fakes) == RunOutcome.NEEDS_HUMAN
    assert _resolves(fakes) == [RESOLVE]  # a session that does not pass is not tried again
    assert "unresolved" in result.summary
    assert len(fakes.of(OPEN_CHANGE_SET)) == 1
    assert finished_end(fakes) == RunEnd(
        stage="resolve_conflicts", attempt=1, limit=MAX_RESOLVE_ATTEMPTS, cause=RunEndCause.OUT_OF_ATTEMPTS
    )


async def test_a_resolution_that_breaks_the_checks_ends_the_run_unpushed() -> None:
    fakes = FakeActivities(
        ci_conflicts=1, sync_script=["conflicted", "up_to_date"], test_failures_after_resolve=MAX_FIX_ATTEMPTS + 1
    )
    result, _ = await run_standard(fakes, "run-sync-ci-red")

    assert result.outcome == RunOutcome.NEEDS_HUMAN  # a person, asked at the `needs_human` gate, ended the loop
    assert [g.stage for g in fakes.gates("record_gate_opened")] == ["needs_human"]
    assert "checks still failing" in result.summary
    assert len(fakes.of(OPEN_CHANGE_SET)) == 1
    last_check = checks(fakes)[-1].attempt
    assert finished_end(fakes) == RunEnd(
        stage="test", attempt=last_check, limit=MAX_FIX_ATTEMPTS, cause=RunEndCause.OUT_OF_ATTEMPTS
    )


async def test_a_pr_conflicting_again_after_the_merges_ends_the_run_needing_a_person() -> None:
    fakes = FakeActivities(merges=True, ci_conflicts=MAX_BASE_SYNCS + 1)
    result, _ = await run_standard(fakes, "run-sync-ci-cap")

    assert _needs_a_person(fakes, result)
    assert [a for a, _ in _syncs(fakes)] == list(range(1, MAX_BASE_SYNCS + 1))
    assert len(fakes.of(WAIT_FOR_CI)) == MAX_BASE_SYNCS + 1
    assert "conflicting with the base branch" in result.summary
    assert fakes.of(MERGE_CHANGE_SET) == []
    assert finished_end(fakes) == RunEnd(
        stage="sync_base", attempt=MAX_BASE_SYNCS, limit=MAX_BASE_SYNCS, cause=RunEndCause.OUT_OF_ATTEMPTS
    )


async def test_an_out_of_date_merge_merges_the_base_and_tries_again() -> None:
    fakes = FakeActivities(merges=True, merge_script=["out_of_date"], sync_script=["merged"])
    result, _ = await run_standard(fakes, "run-sync-out-of-date")

    assert result.outcome == RunOutcome.SUCCEEDED
    assert _syncs(fakes) == [(1, False)]
    assert [m.attempt for m in fakes.of(MERGE_CHANGE_SET)] == [1, 2]  # each merge is a step of its own
    moves = [n for n, _ in fakes.calls if n in {MERGE_CHANGE_SET, SYNC_BASE, WAIT_FOR_CI}]
    assert moves == [WAIT_FOR_CI, MERGE_CHANGE_SET, SYNC_BASE, WAIT_FOR_CI, MERGE_CHANGE_SET]
    assert len(fakes.of(OPEN_CHANGE_SET)) == TWICE
    assert len(fakes.of(WAIT_FOR_CI)) == TWICE
    ready: list[NotifyInput] = [n for n in fakes.of(NOTIFY) if n.notification_type == NotificationType.PRS_READY]
    assert ready == []


async def test_unresolved_conflicts_on_an_out_of_date_merge_end_the_run_needing_a_person() -> None:
    fakes = FakeActivities(
        merge_script=["out_of_date"], sync_script=["conflicted"] * 3, resolve_outcome=StepOutcome.NEEDS_HUMAN
    )
    result, _ = await run_standard(fakes, "run-sync-merge-stuck")

    assert _needs_a_person(fakes, result)


async def test_a_merge_still_out_of_date_after_the_syncs_waits_for_a_person() -> None:
    fakes = FakeActivities(merge_script=["out_of_date"] * (MAX_BASE_SYNCS + 1))
    result, _ = await run_standard(fakes, "run-sync-give-up")

    assert result.outcome == RunOutcome.SUCCEEDED  # the person merged it
    assert len(fakes.of(MERGE_CHANGE_SET)) == MAX_BASE_SYNCS + 1
    assert [a for a, _ in _syncs(fakes)] == list(range(1, MAX_BASE_SYNCS + 1))
    assert next(n.notification_type for n in fakes.of(NOTIFY)) == NotificationType.PRS_READY


def _first(fakes: FakeActivities, name: str, check: str | None = None) -> int:
    """Index of the first call of activity `name` (of shell check `check`), to order calls."""
    return next(i for i, (n, spec) in enumerate(fakes.calls) if n == name and getattr(spec, "check", check) == check)


def _setups(fakes: FakeActivities) -> list[int]:
    """Indexes of the `setup` shell steps among the calls."""
    return [i for i, (n, spec) in enumerate(fakes.calls) if n == SHELL_STEP and spec.check == "setup"]


@pytest.mark.parametrize(
    ("behind_base", "sync_script", "changes_setup", "setups"),
    [
        (False, [], False, 1),  # not behind the base: no merge
        (True, ["merged"], False, 1),  # a merge that changed nothing setup reads
        (True, ["merged"], True, 2),  # a merge that changed a lockfile sets up again
        (True, ["conflicted", "up_to_date"], True, 2),  # so does one a resolve session concluded
    ],
    ids=["not_behind", "merge_keeps_inputs", "merge_changes_inputs", "resolved_changes_inputs"],
)
async def test_a_resumed_branch_is_set_up_before_it_takes_the_base(
    behind_base: bool,  # noqa: FBT001
    sync_script: list[SyncScript],
    changes_setup: bool,  # noqa: FBT001
    setups: int,
) -> None:
    fakes = FakeActivities(
        merges=True, behind_base=behind_base, sync_script=list(sync_script), merge_changes_setup=changes_setup
    )
    result, _ = await run_standard(fakes, "run-sync-prepare")

    assert result.outcome == RunOutcome.SUCCEEDED
    assert len(_setups(fakes)) == setups
    if behind_base:
        assert _setups(fakes)[0] < _first(fakes, SYNC_BASE)  # the merge never runs in a workspace not set up
    if setups == TWICE:
        assert _setups(fakes)[1] > max(i for i, (n, _) in enumerate(fakes.calls) if n == SYNC_BASE)


async def test_conflicts_of_a_resumed_branch_are_resolved_in_a_set_up_workspace() -> None:
    fakes = FakeActivities(merges=True, behind_base=True, sync_script=["conflicted", "up_to_date"])
    result, _ = await run_standard(fakes, "run-sync-prepare-resolve")

    assert result.outcome == RunOutcome.SUCCEEDED
    resolve = next(i for i, (n, s) in enumerate(fakes.calls) if n == "agent_step" and s.prompt_name == RESOLVE[2])
    assert _setups(fakes)[0] < resolve


async def test_a_resumed_branch_whose_setup_fails_needs_a_person_before_any_merge() -> None:
    fakes = FakeActivities(behind_base=True, sync_script=["merged"], setup_outcome=StepOutcome.FAILED_CHECKS)
    result, _ = await run_standard(fakes, "run-sync-prepare-setup")

    assert _needs_a_person(fakes, result)
    assert "setup ended" in result.summary
    assert fakes.of(SYNC_BASE) == []


async def test_a_resumed_branch_whose_conflicts_stay_unresolved_needs_a_person() -> None:
    fakes = FakeActivities(behind_base=True, sync_script=["conflicted"] * 3, resolve_outcome=StepOutcome.NEEDS_HUMAN)
    result, _ = await run_standard(fakes, "run-sync-prepare-conflict")

    assert _needs_a_person(fakes, result)
    end = finished_end(fakes)
    assert end is not None
    assert (end.stage, end.cause) == ("resolve_conflicts", RunEndCause.OUT_OF_ATTEMPTS)
    assert len(_resolves(fakes)) == 1
    assert len(_setups(fakes)) == 1  # set up once, before the merge
