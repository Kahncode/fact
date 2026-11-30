"""The PR description: the default template filled from the run's data, and the framework's part around any body."""

import pytest
from fact.core.activity_contract import DescribeChangeSetInput
from fact.core.classification import ChangedPath, Classification, ClassifySignal, SecurityFinding
from fact.core.enums import StepOutcome
from fact.core.types import CUT_MARKER, RepoCheckout, Task, WorkspaceHandle, cut_text
from fact.worker.pr_body import (
    FOOTER_MARKER,
    CheckResult,
    CriterionResult,
    default_template,
    describe_values,
    full_body,
    render_description,
)
from fact.worker.pull_requests import BODY_MAX_CHARS, PR_BODY_TOO_LONG, update_pr_body
from fact.worker.step_inputs import cut_warnings
from temporalio.exceptions import ApplicationError

REPO = RepoCheckout(full_name="acme/widget", default_branch="main", branch="fact/m1-11")
HANDLE = WorkspaceHandle(run_id="r1", root="/ws/r1", task_queue="q", repos={"acme/widget": "/ws/r1/widget"})


def _task(**extra: object) -> Task:
    values = {
        "key": "task:M1-11",
        "id": "M1-11",
        "title": "Push the branch and open the PR",
        "acceptance_criteria": ["Tests pass", "Costs $5 at most"],
        "path": "tasks/M1/11-open-change-set.md",
        **extra,
    }
    return Task.model_validate(values)


def _described(**extra: object) -> str:
    """Fill the default template for `_task()` (or `task`), with the run's data in `extra`."""
    values = {"run_id": "r1", "handle": HANDLE, "repo": REPO, "task": _task(), "title": "t", "summary": "s", **extra}
    return render_description(default_template(), describe_values(DescribeChangeSetInput.model_validate(values)))


def test_default_body_has_every_section_and_the_framework_adds_its_footer() -> None:
    checks = [
        CheckResult(name="lint", outcome=StepOutcome.PASSED),
        CheckResult(name="test", outcome=StepOutcome.FAILED_CHECKS, summary="`pytest` exited with 1\nmore"),
    ]
    body = _described(summary="Adds $things to the push path.", check_results=checks)
    assert full_body(body, task=_task(), run_url="http://localhost:8000/runs/r1") == (
        "Adds $things to the push path.\n\n## Task\n\n"
        "[M1-11](https://github.com/acme/widget/blob/main/tasks/M1/11-open-change-set.md): Push the branch and open the PR\n\n"
        "### Acceptance criteria\n\n- [ ] Tests pass\n- [ ] Costs $5 at most\n\n"
        "## Checks\n\n- **lint**: passed\n- **test**: failed_checks (`pytest` exited with 1)\n\n"
        f"---\n\n{FOOTER_MARKER}\n\n[fact run](http://localhost:8000/runs/r1)\n"
    )


def test_body_without_path_checks_or_run() -> None:
    task = _task(path=None, acceptance_criteria=[])
    body = full_body(_described(summary="", task=task), task=task, run_url="")
    assert "/blob/" not in body
    assert "(none listed)" in body
    assert "(no checks ran)" in body
    assert "(no summary)" in body
    assert body.endswith("fact run: (no link)\n")


def test_reviewed_criteria_are_a_table() -> None:
    criteria = [
        CriterionResult(text="Tests pass", met=True, evidence="312 passed"),
        CriterionResult(text="a | b", met=False, evidence="line one\nline two"),
        CriterionResult(text="PR shows the table", met=True),
    ]
    body = _described(criteria=criteria)
    assert (
        "| Criterion | Review | Evidence |\n| --- | --- | --- |\n"
        "| Tests pass | ✅ met | 312 passed |\n"
        "| a \\| b | ❌ not met | line one line two |\n"
        "| PR shows the table | ✅ met | - |\n"
    ) in body
    assert "- [ ]" not in body


@pytest.mark.parametrize(("pr_count", "reference"), [(1, "Closes acme/tracker#12"), (2, "Part of acme/tracker#12")])
def test_issue_task_links_its_issue_fully_qualified(pr_count: int, reference: str) -> None:
    """The issue lives in acme/tracker, the PR in acme/widget: only `owner/repo#n` reaches it, from the footer."""
    task = _task(key="gh:acme/tracker#12", id="12", path=None)
    body = _described(task=task)
    assert "## Task\n\nacme/tracker#12: Push the branch and open the PR\n\n### Acceptance" in body
    assert full_body(body, task=task, run_url="", pr_count=pr_count).endswith(
        f"{FOOTER_MARKER}\n\n{reference}\n\nfact run: (no link)\n"
    )


def test_a_project_body_keeps_the_framework_footer_and_review() -> None:
    """Whatever the `describe` slot wrote, the framework adds `## Review` once classified, and its footer."""
    task = _task(key="gh:acme/widget#12", id="12")
    classification = Classification(route="auto_merge", risk="low", door="two_way")
    body = full_body("Our own words.\n\n", task=task, run_url="http://fact/r1", classification=classification)
    assert body.startswith("Our own words.\n\n## Review\n\n**Auto-merge**")
    assert body.endswith(f"---\n\n{FOOTER_MARKER}\n\nCloses acme/widget#12\n\n[fact run](http://fact/r1)\n")


def test_an_unknown_placeholder_in_a_template_is_refused() -> None:
    with pytest.raises(ValueError, match=r"unknown placeholder \$nope"):
        render_description("$summary $nope", {"summary": "s"})


def test_assumptions_are_listed_after_the_summary() -> None:
    body = _described(assumptions=["Retries default to 3.", "Names\nfollow the API."], spec_ambiguous=True)
    assert body.startswith(
        "s\n\n## Assumptions\n\nThe implementation found the spec ambiguous.\n\n"
        "- Retries default to 3.\n- Names follow the API.\n\n## Task\n"
    )


def test_without_assumptions_there_is_no_section() -> None:
    body = _described(assumptions=[])
    assert "Assumptions" not in body
    assert body.startswith("s\n\n## Task\n")


def test_review_section_lists_reasons_signals_judgments_and_findings() -> None:
    classification = Classification(
        route="human_review",
        reasons=["changes the API surface: `api/openapi.json`", "high risk: touches auth"],
        signals=[ClassifySignal(name="api_change", paths=[ChangedPath(repo="acme/widget", path="api/openapi.json")])],
        risk="high",
        risk_reason="touches auth",
        door="one_way",
        door_reason="drops a column",
        security_findings=[SecurityFinding(file="auth.py", line=4, message="token logged")],
    )
    body = full_body("s", task=_task(), run_url="", classification=classification)
    assert (
        "s\n\n## Review\n\n**Needs review** (`fact:needs-review`):\n\n"
        "- changes the API surface: `api/openapi.json`\n- high risk: touches auth\n\n"
        "### Signals\n\n- `api_change`: `api/openapi.json`\n\n"
        "### Risk and reversibility\n\n- **Risk**: high: touches auth\n- **Door**: one-way: drops a column\n\n"
        "### Security findings\n\n- `auth.py:4` token logged\n\n---\n"
    ) in body


def test_auto_merge_review_section() -> None:
    body = full_body("s", task=_task(), run_url="", classification=Classification(route="auto_merge", risk="low"))
    assert "## Review\n\n**Auto-merge** (`fact:auto-merge`)" in body
    assert "fact:needs-review" not in body
    assert "### Signals\n\nNone." in body


async def test_a_pr_body_over_githubs_limit_fails_rather_than_being_cut() -> None:
    with pytest.raises(ApplicationError) as failed:
        await update_pr_body(None, "acme/widget", 1, "x" * (BODY_MAX_CHARS + 1))  # type: ignore[arg-type]
    assert (failed.value.type, failed.value.non_retryable) == (PR_BODY_TOO_LONG, True)


def test_an_agent_input_fact_cut_is_a_warning_naming_it() -> None:
    cut = cut_text("x" * 100, 80)
    warnings = cut_warnings({"task_body": "whole", "context": cut})
    assert len(warnings) == 1
    assert warnings[0].startswith(f"`context` was cut before the agent got it: {CUT_MARKER}: its end is cut")
