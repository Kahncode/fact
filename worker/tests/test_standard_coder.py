"""
`Standard`'s experiments on what writes the code: the variant's harness does, review and learn stay on the workflow's.

`coder`'s variants run `ship`'s sessions too, `sonnet_coder`'s and `sonnet_coder_complex`'s leave them.

A step's call names its harness (`harness=`) for that call alone: the next call runs on the declared one again.
"""

import pytest
from experiment_workflows import ExperimentFakes
from fact.core.activity_contract import AGENT_STEP
from fact.core.enums import RunOutcome, StepOutcome
from fact.core.experiments import Assignment
from fact.core.gates import GateDecision
from fact.core.harness_spec import Harness
from fact.core.types import RunInput, StepResult
from fact.sdk import claude_code, codex
from standard_env import load_standard
from standard_fakes import FakeActivities
from standard_harness import run_standard
from standard_inputs import MET, REPLY, UNMET, run_input
from standard_question_fakes import blocked
from standard_variants import CodexOnce, Reviewed

CODEX = codex(model="a-payload-s-model")
CODEX_VARIANT = Assignment(variant="codex_any", payload={"model": CODEX.model})
OPUS = load_standard().CLAUDE_CODE
SONNET = claude_code(model="sonnet")
SONNET_VARIANT = Assignment(variant="sonnet")
PI = load_standard().PI
DECLARED = ["coder", "sonnet_coder", "sonnet_coder_complex"]
NEEDS_CHANGES = {"status": "done", "summary": "one unmet", "criteria": [MET, UNMET], "findings": []}


def _coder(run: RunInput, variant: Assignment | None) -> RunInput:
    """Return the run with `coder` declared, and forced to `variant` (None: the default)."""
    forced = {} if variant is None else {"coder": variant}
    return run.model_copy(update={"experiments": forced, "declared_experiments": ["coder"]})


def _on(harness: Harness) -> tuple[str, str | None]:
    return harness.name, harness.model


def _harnesses(fakes: FakeActivities) -> dict[str, set[tuple[str, str | None]]]:
    """Return each prompt's harnesses: those its sessions ran on."""
    found: dict[str, set[tuple[str, str | None]]] = {}
    for spec in fakes.of(AGENT_STEP):
        found.setdefault(spec.prompt_name, set()).add(_on(spec.harness))
    return found


def _every_session() -> FakeActivities:
    """Return a run that needs every session: a question, checks fixes, address, a CI fix and a person's rework."""
    return FakeActivities(
        implement_script=[blocked("v1 or v2?")],  # a question: its answer resumes the session, on its harness too
        gate_decisions=[GateDecision.APPROVE],
        test_failures=1,
        test_failures_after_address=1,
        review=StepResult(outcome=StepOutcome.PASSED, summary="one unmet", outputs=NEEDS_CHANGES),
        ci_failures=1,
        review_script=["changes_requested", "merged"],
        review_reply=[StepResult(outcome=StepOutcome.PASSED, outputs={**REPLY, "decision": "implement"})],
    )


async def test_a_codex_variant_writes_the_code_on_its_payload_s_model_and_review_and_learn_stay_on_opus() -> None:
    fakes = _every_session()
    result, _ = await run_standard(fakes, "run-coder", _coder(run_input(), CODEX_VARIANT), workflow_cls=Reviewed)

    assert result.outcome == RunOutcome.SUCCEEDED
    ran = _harnesses(fakes)
    code = ("implement", "fix_checks", "address_review", "fix_ci", "describe_change", "classify", "review_reply")
    assert {prompt: ran[prompt] for prompt in code} == {prompt: {_on(CODEX)} for prompt in code}
    assert {prompt: ran[prompt] for prompt in ("review", "learn")} == {p: {_on(OPUS)} for p in ("review", "learn")}
    implement = [s for s in fakes.of(AGENT_STEP) if s.prompt_name == "implement"]
    assert implement[1].resume_session_id == "s-1"  # the resume after the question, then the rework's session


async def test_without_a_variant_every_step_runs_on_the_workflows_harness() -> None:
    fakes = FakeActivities(test_failures=1, ci_failures=1)
    result, _ = await run_standard(fakes, "run-coder-default", _coder(run_input(), None))

    assert result.outcome == RunOutcome.SUCCEEDED
    assert {_on(spec.harness) for spec in fakes.of(AGENT_STEP)} == {_on(OPUS)}


async def test_sonnet_writes_the_code_and_every_other_session_stays_on_opus() -> None:
    fakes = _every_session()
    run = run_input().model_copy(
        update={"experiments": {"sonnet_coder": SONNET_VARIANT}, "declared_experiments": DECLARED}
    )
    result, _ = await run_standard(fakes, "run-sonnet", run, workflow_cls=Reviewed)

    assert result.outcome == RunOutcome.SUCCEEDED
    code = ("implement", "fix_checks", "address_review")
    kept = ("review", "learn", "fix_ci", "describe_change", "classify", "review_reply")
    expected = {prompt: {_on(SONNET)} for prompt in code} | {prompt: {_on(OPUS)} for prompt in kept}
    ran = _harnesses(fakes)
    assert {prompt: ran[prompt] for prompt in expected} == expected


@pytest.mark.parametrize(
    ("complexity", "given", "coder", "exposed"),
    [
        ("trivial", {"sonnet_coder": SONNET_VARIANT}, SONNET, {"coder": "default", "sonnet_coder": "sonnet"}),
        ("standard", {}, OPUS, {"coder": "default", "sonnet_coder": "default"}),
        ("complex", {"sonnet_coder": SONNET_VARIANT}, OPUS, {"coder": "default", "sonnet_coder_complex": "default"}),
        (
            "complex",
            {"sonnet_coder_complex": SONNET_VARIANT},
            SONNET,
            {"coder": "default", "sonnet_coder_complex": "sonnet"},
        ),
        ("standard", {"coder": CODEX_VARIANT, "sonnet_coder": SONNET_VARIANT}, CODEX, {"coder": "codex_any"}),
        ("complex", {"coder": Assignment(variant="pi"), "sonnet_coder_complex": SONNET_VARIANT}, PI, {"coder": "pi"}),
    ],
)
async def test_a_run_reads_the_sonnet_experiment_of_its_complexity_unless_it_got_a_coder(
    complexity: str, given: dict[str, Assignment], coder: Harness, exposed: dict[str, str]
) -> None:
    fakes, experiments = FakeActivities(), ExperimentFakes()
    run = run_input().model_copy(
        update={
            "complexity": complexity,
            "experiments": given,
            "declared_experiments": DECLARED,
        }
    )
    await run_standard(fakes, "run-arm", run, real=[experiments.record_exposure])

    ran = _harnesses(fakes)
    assert (ran["implement"], ran["review"]) == ({_on(coder)}, {_on(OPUS)})
    assert {e.experiment: e.variant for e in experiments.exposures} == exposed


async def test_a_call_s_harness_holds_for_that_call_alone() -> None:
    fakes = FakeActivities()
    await run_standard(fakes, "run-codex-once", workflow_cls=CodexOnce)

    assert [_on(s.harness) for s in fakes.of(AGENT_STEP) if s.prompt_name == "implement"] == [_on(codex()), _on(OPUS)]
