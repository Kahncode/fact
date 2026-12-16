"""The factory's `onboard` workflow (`factory/.fact/workflows/onboard.py`) on fake activities."""

import pytest
from fact.core.activity_contract import (
    ACTIVATE_PROJECT,
    AGENT_STEP,
    DETECT_HOME,
    OPEN_CHANGE_SET,
    PREPARE_WORKSPACE,
    RECORD_GATE_OPENED,
    REPORT_STATUS,
    SCRIPT_STEP,
    SEED_HOME,
)
from fact.core.enums import OutputType, RunOutcome, StepOutcome
from fact.core.gates import GateAnswer, GateDecision
from fact.core.harness_protocol import HarnessRequest
from fact.core.onboarding import HomeState
from fact.harness.claude_code.adapter import build_argv
from onboard_env import (
    APPROVE,
    CHOICES,
    CONNECTED,
    DIFF,
    NOTES,
    REVIEW,
    Onboard,
    Onboarding,
    _asked,
    _gate,
    _home,
    _run,
)
from standard_env import RUNNER_QUEUE
from standard_fakes import FakeActivities
from standard_inputs import BRANCH, PR


@pytest.mark.parametrize("state", [HomeState.NO_FACT, HomeState.EMPTY])
async def test_a_home_without_fact_gets_the_template_through_a_pr_then_is_activated(state: HomeState) -> None:
    onboarding = Onboarding(_home(state), decisions=REVIEW)

    result, fakes = await _run(onboarding)

    assert result.outcome == RunOutcome.SUCCEEDED
    assert _asked(onboarding) == ["review"]  # no `configure`: the choices came with the task
    assert "configure" not in {stage["id"] for stage in Onboard.manifest()}
    review = _gate(onboarding, "review").details
    assert review["diff"] == DIFF
    # each gate says its card, the project it is about and, for review, what approving does
    assert (review["card"], review["subject"], review["approve_label"]) == ("review", "widget", "Open PR")
    assert review["decline_label"] == "Request changes"
    connect = _gate(onboarding, "connect").details
    assert (connect["card"], connect["subject"]) == ("connect", "widget")
    asked = [r.detail for r in fakes.of(REPORT_STATUS) if r.event == "gate_opened"]
    connect_comment = "(choose **Connect a runner** or **Connect later** in fact's inbox)"
    review_comment = "(choose **Open PR**, **Request changes** or **Stop** in fact's inbox)"
    assert asked == [  # the task's comment names the buttons the cards show
        f"This project needs a machine to run its tasks. {connect_comment}",
        f"Review the config fact wrote for this project. Nothing is on your default branch yet. {review_comment}",
    ]
    [scaffold, _, shown] = onboarding.of(SCRIPT_STEP)
    assert scaffold.input["choices"] == CHOICES  # New project's, from the run input
    assert shown.input["diff_only"]  # review shows the diff as the agents left it
    filled = state == HomeState.NO_FACT  # an empty repository has nothing to read
    assert [a.prompt_name for a in onboarding.of(AGENT_STEP)] == (["write"] if filled else [])
    assert _gate(onboarding, "review").details["notes"] == (NOTES if filled else "")
    assert onboarding.queues["check"] == RUNNER_QUEUE  # the check ran in the runner, not in a factory process
    assert len(onboarding.of(SEED_HOME)) == (1 if state == HomeState.EMPTY else 0)
    assert fakes.of(PREPARE_WORKSPACE)[0].shallow
    assert len(fakes.of(OPEN_CHANGE_SET)) == 1
    [activated] = onboarding.of(ACTIVATE_PROJECT)
    assert (activated.project, activated.task_key) == ("widget", "fact:_factory/onboard-widget")
    assert {o.output_type for o in result.outputs} == {OutputType.CHANGE_SET, OutputType.PROJECT}


async def test_a_home_whose_fact_is_valid_is_activated_on_approval_without_a_pr() -> None:
    onboarding = Onboarding(_home(HomeState.FACT), diff="", decisions=REVIEW)

    result, fakes = await _run(onboarding)

    assert result.outcome == RunOutcome.SUCCEEDED
    assert _asked(onboarding) == ["review"]
    assert _gate(onboarding, "review").details["approve_label"] == "Activate project"
    assert fakes.of(OPEN_CHANGE_SET) == []
    assert len(onboarding.of(ACTIVATE_PROJECT)) == 1


async def test_an_open_onboarding_pr_is_waited_on_again_without_another() -> None:
    onboarding = Onboarding(_home(HomeState.PR_OPEN, pr=PR), decisions=CONNECTED)

    result, fakes = await _run(onboarding)

    assert result.outcome == RunOutcome.SUCCEEDED
    assert _asked(onboarding) == []
    assert onboarding.of(SCRIPT_STEP) == []  # nothing written again
    [opened] = fakes.of(OPEN_CHANGE_SET)  # GitHub's open PR on the task branch is reused, never a second one
    assert opened.branch == BRANCH
    assert len(onboarding.of(ACTIVATE_PROJECT)) == 1


@pytest.mark.parametrize("state", [HomeState.ARCHIVED, HomeState.REGISTERED])
async def test_an_archived_or_registered_home_ends_the_run_at_detect(state: HomeState) -> None:
    onboarding = Onboarding(_home(state))

    result, fakes = await _run(onboarding)

    assert (result.outcome, result.summary) == (RunOutcome.NEEDS_HUMAN, f"the home is {state}")
    assert fakes.of(PREPARE_WORKSPACE) == []
    assert onboarding.of(ACTIVATE_PROJECT) == []


async def test_a_closed_pr_ends_the_run_stopped() -> None:
    onboarding = Onboarding(_home(HomeState.NO_FACT), decisions=REVIEW)

    result, _ = await _run(onboarding, FakeActivities(gate_decisions=None, pr_state="closed"))

    assert result.outcome == RunOutcome.STOPPED
    assert onboarding.of(ACTIVATE_PROJECT) == []


async def test_a_rejected_review_ends_the_run_needs_human() -> None:
    onboarding = Onboarding(_home(HomeState.NO_FACT), decisions={"review": GateDecision.REJECT})

    result, fakes = await _run(onboarding)

    assert result.outcome == RunOutcome.NEEDS_HUMAN
    assert fakes.of(OPEN_CHANGE_SET) == []


async def test_a_review_rejected_with_a_note_runs_write_again_with_it() -> None:
    note = "lint is `npm run lint`, not eslint directly"
    onboarding = Onboarding(_home(HomeState.NO_FACT), decisions=REVIEW, review_notes=[note])

    result, fakes = await _run(onboarding)

    assert result.outcome == RunOutcome.SUCCEEDED
    assert _asked(onboarding) == ["review", "review"]
    first, again = onboarding.of(AGENT_STEP)
    assert (first.prompt_name, again.prompt_name) == ("write", "write")
    assert note not in first.context
    assert note in again.context
    assert len(fakes.of(OPEN_CHANGE_SET)) == 1


async def test_a_fact_dir_the_check_refuses_is_repaired_until_it_passes() -> None:
    onboarding = Onboarding(
        _home(HomeState.FACT, range_ok=False),
        diff="",
        check_outcomes=[StepOutcome.FAILED_ERROR, StepOutcome.FAILED_ERROR],
        decisions=REVIEW,
    )

    result, _ = await _run(onboarding)

    assert result.outcome == RunOutcome.SUCCEEDED
    repairs = onboarding.of(AGENT_STEP)  # a person wrote this `.fact/`: no `write` session fills it in
    assert [(r.stage_id, r.prompt_name) for r in repairs] == [("write", "repair")] * 2
    assert "cannot import name 'Old'" in repairs[0].context  # the check's output
    assert [s.stage_id for s in onboarding.of(SCRIPT_STEP)] == ["scaffold", "check", "check", "check", "scaffold"]
    assert _asked(onboarding) == ["review"]


async def test_out_of_repairs_the_check_asks_at_the_needs_human_gate() -> None:
    onboarding = Onboarding(
        _home(HomeState.FACT), check_outcome=StepOutcome.FAILED_CHECKS, decisions={"needs_human": GateDecision.REJECT}
    )

    result, _ = await _run(onboarding)

    assert result.outcome == RunOutcome.NEEDS_HUMAN
    assert _asked(onboarding) == ["needs_human"]
    details = _gate(onboarding, "needs_human").details
    assert "after 3 fix sessions" in details["summary"]
    assert details["human_need"] == "retry"


async def test_the_agents_read_edit_and_run_git_but_have_no_general_shell() -> None:
    onboarding = Onboarding(_home(HomeState.NO_FACT), check_outcomes=[StepOutcome.FAILED_ERROR], decisions=REVIEW)

    await _run(onboarding)

    sessions = onboarding.of(AGENT_STEP)
    assert {s.prompt_name for s in sessions} == {"write", "repair"}
    for session in sessions:
        assert session.factory_prompts  # the factory's own prompts, never the repository's
        argv = build_argv(HarnessRequest(prompt="x", tools=list(session.harness.tools)), ["claude"])
        allowed = argv[argv.index("--allowedTools") + 1 :]
        assert "Bash(git:*)" in allowed
        assert "Bash" not in allowed  # git only, no general shell
        assert argv[argv.index("--permission-mode") + 1] == "dontAsk"  # nothing the rules do not allow runs


async def test_connect_opens_at_the_start_and_the_other_stages_go_on_meanwhile() -> None:
    onboarding = Onboarding(_home(HomeState.NO_FACT), decisions={"review": APPROVE})
    later = GateAnswer(gate_id="connect-1", decision=APPROVE)

    result, _ = await _run(onboarding, connect=later)

    assert result.outcome == RunOutcome.SUCCEEDED
    order = [(n, getattr(spec, "stage_id", "")) for n, spec in onboarding.calls if n != DETECT_HOME]
    assert order[0] == (RECORD_GATE_OPENED, "connect")  # first, once `detect` found a home to onboard
    assert (SCRIPT_STEP, "scaffold") in order  # the agents' stages ran while it was open
    opened = _gate(onboarding, "connect")
    assert not opened.waits  # the run is not `waiting` on it meanwhile
    assert "connect" in {stage["id"] for stage in Onboard.manifest()}


async def test_activate_waits_for_connect_and_runs_once_connect_later_answers_it() -> None:
    onboarding = Onboarding(_home(HomeState.NO_FACT), decisions={"review": APPROVE})
    later = GateAnswer(gate_id="connect-1", decision=APPROVE)  # Connect later, from the onboarding view

    result, fakes = await _run(onboarding, connect=later)  # answered only once the PR merged and the run waits

    assert result.outcome == RunOutcome.SUCCEEDED
    assert len(fakes.of(OPEN_CHANGE_SET)) == 1
    assert len(onboarding.of(ACTIVATE_PROJECT)) == 1
