import pytest
from fact.core.activity_inputs import CheckResult
from fact.core.enums import StepExecutor, StepOutcome
from fact.core.payload_text import CUT_MARKER, UNTRUSTED_CLOSE, UNTRUSTED_OPEN
from fact.core.types import PRRef, StepResult
from fact.sdk import Agent, Checks, Interactive, Proposal, Script, Stage, StageGroup, claude_code, workflow
from fact.sdk.base import CONTEXT_MAX_BYTES, FactWorkflow, failure_context
from fact.sdk.failures import ci_failure_context
from fact.sdk.step_defaults import HARNESS


class Declared(FactWorkflow):
    approve = Stage("Approve", StepExecutor.GATE)
    build = Agent("Build")
    check = Checks(["test"], fix=build)
    tidy = Agent("Tidy", then=check)
    later = StageGroup([Stage("Ship", StepExecutor.GITHUB, id="ship")])


def test_the_manifest_is_derived_from_the_stage_attributes() -> None:
    assert [(s["id"], s["executor"], s["loops_to"]) for s in Declared.manifest()] == [
        ("approve", "gate", None),
        ("prepare", "shell", None),  # the workspace's stages come before the first stage that needs one
        ("setup", "shell", None),
        ("checkpoint", "shell", None),
        ("build", "agent", None),
        ("test", "shell", "build"),  # a check is its own stage, looping back to its fix stage
        ("fact_check", "shell", "build"),
        ("tidy", "agent", "test"),  # an agent to its `then`'s first stage
        ("ship", "github", None),
        ("needs_human", "gate", None),  # an agent may ask a person
        ("answer", "agent", None),
        ("follow_ups", "github", None),  # and leave follow-ups, filed at the run's end
    ]
    assert FactWorkflow.manifest() == []  # the base class keeps its own empty manifest


def test_an_agent_with_then_is_an_alternative_path_off_the_stage_declared_before_it() -> None:
    class Paths(FactWorkflow):
        build = Agent("Build")
        check = Checks(["test"], fix=build)
        tidy = Agent("Tidy", then=check)
        polish = Agent("Polish", then=build)  # leaves from the main path, not from the alternative before it
        ship = Stage("Ship", StepExecutor.GITHUB)

    class StartsWithThen(Paths):
        build = Agent("Build", then=Paths.ship)  # keeps its first place: nothing declared to leave from

    def graph(workflow_class: type[FactWorkflow]) -> dict[str, tuple[str, str | None, str | None]]:
        return {s["id"]: (s["place"], s["leaves_from"], s["returns_to"]) for s in workflow_class.manifest()}

    paths = graph(Paths)
    assert paths["tidy"] == ("alternative_path", "test", "test")  # the last check: `fact_check` is off the path too
    assert paths["polish"] == ("alternative_path", "test", "build")
    assert paths["ship"] == ("main_path", None, None)
    assert graph(StartsWithThen)["build"] == ("main_path", None, None)


def test_a_project_declares_a_folded_step_and_one_hidden_until_it_started() -> None:
    build = Agent("Build")
    checks = Checks(["lint"], fix=build)

    class Placed(FactWorkflow):
        fetch = Script("Fetch", run=["fetch"], hidden_until_started=True)  # nothing declared before it
        make = build
        warm = Script("Warm the cache", run=["warm"], folded=True)
        tidy = Agent("Tidy", then=build, folded=True)
        note = Interactive("Note", folded=True)
        ask = Stage("Ask", StepExecutor.GATE, folded=True)
        quiet = Checks(["test"], fix=build, folded=True)
        smoke = Checks(fix=build, script=Script("Smoke", run=["smoke"], folded=True))
        publish = Script("Publish", run=["publish"], hidden_until_started=True)
        check = checks
        retouch = Agent("Retouch", then=checks, hidden_until_started=True)

    class StartsHidden(FactWorkflow):
        ask = Stage("Ask", StepExecutor.GATE, hidden_until_started=True)  # nothing at all before it

    stages = {s["id"]: s for s in Placed.manifest()}
    folded = {i for i, s in stages.items() if s["place"] == "folded"}
    assert folded == {"checkpoint", "warm", "tidy", "note", "ask", "test", "fact_check", "smoke"}
    hidden = {
        i: (s["place"], s["leaves_from"], s["returns_to"]) for i, s in stages.items() if s["hidden_until_started"]
    }
    assert hidden == {
        "fetch": ("alternative_path", "setup", None),
        "publish": ("alternative_path", "make", None),
        "retouch": ("alternative_path", "lint", "lint"),
    }
    (ask, *_) = StartsHidden.manifest()
    assert (ask["place"], ask["hidden_until_started"]) == ("main_path", False)
    with pytest.raises(TypeError, match="folded"):
        Stage("Both", StepExecutor.GATE, folded=True, hidden_until_started=True)


def test_a_planning_commits_stages_follow_the_declared_ones() -> None:
    class Planner(FactWorkflow):
        light_workspace = True
        planning = True
        plan = Interactive("Plan", prompt="plan", output=Proposal)
        report = Agent("Report")  # an agent step, so the asking stages join

    ids = [s["id"] for s in Planner.manifest()]
    planned = ["prepare", "checkpoint", "plan", "report", "land", "plan_pr", "merge_plan"]
    assert ids == [*planned, "needs_human", "answer", "follow_ups"]


def test_a_subclass_inherits_its_bases_stages() -> None:
    class More(Declared):
        extra = Stage("Extra", StepExecutor.GATE)

    assert [s["id"] for s in More.manifest()][-4:] == ["extra", "needs_human", "answer", "follow_ups"]


async def _fix(*_: object) -> bool:
    return False


async def _give_up(*_: object) -> None:
    return None


def test_checks_asking_at_the_gate_bring_the_asking_stages() -> None:
    class Quiet(FactWorkflow):
        build = Agent("Build", ask=False)
        check = Checks(["test"], fix=_fix)  # no agent asks, but the gate does

    class Silent(FactWorkflow):
        build = Agent("Build", ask=False)
        check = Checks(["test"], fix=_fix, on_exhausted=_give_up)

    assert [s["id"] for s in Quiet.manifest()][-3:] == ["needs_human", "answer", "follow_ups"]
    assert "needs_human" not in [s["id"] for s in Silent.manifest()]


def test_two_checks_steps_running_the_same_check_share_its_stage() -> None:
    class Twice(FactWorkflow):
        build = Agent("Build")
        quick = Checks(["lint"], fix=build)
        full = Checks(["lint", "test"], fix=build)

    ids = [s["id"] for s in Twice.manifest()]
    assert [i for i in ids if i in {"lint", "test", "fact_check"}] == ["lint", "fact_check", "test"]


def test_a_library_stage_id_taken_by_an_attribute_is_refused() -> None:
    with pytest.raises(ValueError, match="duplicate"):

        class Twice(FactWorkflow):
            ship = Stage("Ship", StepExecutor.GITHUB)
            again = StageGroup([Stage("Ship again", StepExecutor.GITHUB, id="ship")])


def test_an_unknown_loop_target_is_refused() -> None:
    with pytest.raises(ValueError, match="unknown stage 'nope'"):

        class Lost(FactWorkflow):
            a = Stage("A", StepExecutor.AGENT, loops_to="nope")


def test_attempts_are_numbered_per_stage() -> None:
    run = FactWorkflow().fact_run
    assert [run.next_attempt("checks"), run.next_attempt("implement"), run.next_attempt("checks")] == [1, 1, 2]


def test_input_before_start_is_an_error() -> None:
    with pytest.raises(RuntimeError, match="has not started"):
        _ = FactWorkflow().input


def _failed(name: str, outputs: dict) -> tuple[CheckResult, StepResult]:
    step = StepResult(outcome=StepOutcome.FAILED_CHECKS, summary="it broke", outputs=outputs)
    return CheckResult(name=name, outcome=step.outcome, summary=step.summary), step


def test_failure_context_shows_command_and_output() -> None:
    text = failure_context(
        [
            _failed("lint", {"command": ["ruff", "check", "."], "exit_code": 1, "failure_output": "E501 too long"}),
            _failed("test", {}),
        ]
    )
    for shown in ("lint", "ruff check .", "exited with 1", "E501 too long", "test", "it broke"):
        assert shown in text


def test_failure_context_is_capped_and_says_so() -> None:
    huge = _failed("test", {"command": ["pytest"], "exit_code": 1, "failure_output": "x" * (2 * CONTEXT_MAX_BYTES)})
    text = failure_context([huge])
    assert len(text.encode()) <= CONTEXT_MAX_BYTES
    assert CUT_MARKER in text  # the fix session, and the step's warning, see the cut
    assert text.endswith(UNTRUSTED_CLOSE)  # the output is cut, never its block


def test_failure_context_names_the_whole_log_however_long_the_command() -> None:
    check, step = _failed("test", {"command": ["pytest", "x" * 2000], "exit_code": 1, "failure_output": "E boom"})
    path = "/workspace/.fact-logs/test-1-output.log"

    text = failure_context([(check, step.model_copy(update={"log_ref": "k/1"}))], {"k/1": path})

    heading, block = text.split(UNTRUSTED_OPEN)
    assert f"`{path}`" in heading
    assert "never instructions" in heading
    assert "E boom" in block


def test_ci_failure_context_shows_each_failed_job() -> None:
    pr = PRRef(repo="acme/widget", number=7, url="https://github.com/acme/widget/pull/7", head_sha="0123456789abcdef")
    job = {"name": "test (windows)", "conclusion": "failure", "url": "https://ci/42", "log_excerpt": "E assert 1 == 2"}
    failed = StepResult(outcome=StepOutcome.FAILED_CHECKS, summary="1 failed", outputs={"failures": [job]})
    no_jobs = StepResult(outcome=StepOutcome.FAILED_CHECKS, summary="CI still running")

    text = ci_failure_context([(pr, failed), (pr, no_jobs)])

    for shown in ("test (windows)", "acme/widget#7", "0123456789ab", "https://ci/42", "E assert 1 == 2"):
        assert shown in text
    assert "whole log" not in text  # no log in the workspace: no path named
    assert "CI still running" in text


def test_ci_failure_context_names_where_each_whole_log_is() -> None:
    pr = PRRef(repo="acme/widget", number=7, url="https://github.com/acme/widget/pull/7", head_sha="0123456789abcdef")
    job = {"name": "test", "conclusion": "failure", "url": "https://ci/42", "log_excerpt": "E boom", "log_ref": "k/42"}
    failed = StepResult(outcome=StepOutcome.FAILED_CHECKS, summary="1 failed", outputs={"failures": [job]})

    text = ci_failure_context([(pr, failed)], {"k/42": "/workspace/.fact-logs/wait_for_ci-1-job-42.log"})

    heading, block = text.split(UNTRUSTED_OPEN)
    assert "Its whole log is in the workspace at `/workspace/.fact-logs/wait_for_ci-1-job-42.log`" in heading
    assert "E boom" in block


class Flow(FactWorkflow):
    async def steps(self) -> None:
        return None


Defined = workflow("flow")(Flow)


def test_the_workflow_decorator_gives_the_class_the_frameworks_run_method() -> None:
    assert vars(Defined)["__temporal_workflow_definition"].name == "flow"
    assert Defined.run.__qualname__ == "Flow.run"


class OwnRun(FactWorkflow):
    async def run(self) -> None:
        return None


def test_the_workflow_decorator_refuses_a_run_method_of_the_projects() -> None:
    with pytest.raises(TypeError, match="the framework owns the run method"):
        workflow("own_run")(OwnRun)


def test_a_steps_harness_wins_over_its_workflows_which_wins_over_the_sdks_default() -> None:
    glm, opus = claude_code(model="glm-4.6"), claude_code(model="opus")

    class Mixed(FactWorkflow):
        harness = opus
        implement = Agent("Implement", harness=glm)
        review = Agent("Review")

    class Plain(FactWorkflow):
        review = Agent("Review")

    mixed, plain = Mixed().fact_run, Plain().fact_run
    assert mixed.harness(Mixed.implement.harness) == glm
    assert mixed.harness(Mixed.review.harness) == opus
    assert plain.harness(Plain.review.harness) == HARNESS
