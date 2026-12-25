"""
`Standard`'s `coder` experiment: its variant's harness writes the code, review and learn stay on the workflow's.

A step's call names its harness (`harness=`) for that call alone: the next call runs on the declared one again.
"""

from fact.core.activity_contract import AGENT_STEP
from fact.core.enums import RunOutcome, StepOutcome
from fact.core.experiments import Assignment
from fact.core.gates import GateDecision
from fact.core.harness_spec import Harness
from fact.core.types import RunInput, StepResult
from fact.sdk import codex
from standard_env import load_standard
from standard_fakes import FakeActivities
from standard_harness import run_standard
from standard_inputs import MET, REPLY, UNMET, run_input
from standard_question_fakes import blocked
from standard_variants import CodexOnce, Reviewed

CODEX = codex()
OPUS = load_standard().CLAUDE_CODE
NEEDS_CHANGES = {"status": "done", "summary": "one unmet", "criteria": [MET, UNMET], "findings": []}


def _coder(run: RunInput, variant: str | None) -> RunInput:
    """Return the run with `coder` declared, and forced to `variant` (None: the default)."""
    forced = {} if variant is None else {"coder": Assignment(variant=variant)}
    return run.model_copy(update={"experiments": forced, "declared_experiments": ["coder"]})


def _on(harness: Harness) -> tuple[str, str | None]:
    return harness.name, harness.model


def _harnesses(fakes: FakeActivities) -> dict[str, set[tuple[str, str | None]]]:
    """Return each prompt's harnesses: those its sessions ran on."""
    found: dict[str, set[tuple[str, str | None]]] = {}
    for spec in fakes.of(AGENT_STEP):
        found.setdefault(spec.prompt_name, set()).add(_on(spec.harness))
    return found


async def test_the_codex_variant_writes_the_code_on_codex_and_review_and_learn_stay_on_opus() -> None:
    fakes = FakeActivities(
        implement_script=[blocked("v1 or v2?")],  # a question: its answer resumes the session, on Codex too
        gate_decisions=[GateDecision.APPROVE],
        test_failures=1,
        test_failures_after_address=1,
        review=StepResult(outcome=StepOutcome.PASSED, summary="one unmet", outputs=NEEDS_CHANGES),
        ci_failures=1,
        review_script=["changes_requested", "merged"],
        review_reply=[StepResult(outcome=StepOutcome.PASSED, outputs={**REPLY, "decision": "implement"})],
    )
    result, _ = await run_standard(fakes, "run-coder", _coder(run_input(), "codex"), workflow_cls=Reviewed)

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


async def test_a_call_s_harness_holds_for_that_call_alone() -> None:
    fakes = FakeActivities()
    await run_standard(fakes, "run-codex-once", workflow_cls=CodexOnce)

    assert [_on(s.harness) for s in fakes.of(AGENT_STEP) if s.prompt_name == "implement"] == [_on(CODEX), _on(OPUS)]
