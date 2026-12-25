"""`Standard` classifies the change set once CI is green, labels its PRs, and again when a base sync moves a head."""

import pytest
from fact.core.activity_contract import (
    AGENT_STEP,
    CLASSIFY_SIGNALS,
    LABEL_CHANGE_SET,
    MERGE_CHANGE_SET,
    NOTIFY,
    OPEN_CHANGE_SET,
    POST_COMMENT,
    REQUEST_REVIEW,
    SCRIPT_STEP,
    WAIT_FOR_REVIEW,
)
from fact.core.classification import ChangedPath, ClassifyPaths, ClassifySignal
from fact.core.enums import NotificationType, RunOutcome, StepOutcome
from fact.core.types import StepResult
from standard_classifier_fakes import RATED_HIGH, scripted
from standard_fakes import FakeActivities
from standard_harness import run_standard
from standard_inputs import MET, PR, REPO, run_input

TWICE = 2
SCHEMA = ClassifySignal(name="schema_change", paths=[ChangedPath(repo=REPO, path="core/migrations/0009.py")])


async def test_a_signal_routes_to_review_and_the_session_gets_the_context() -> None:
    fakes = FakeActivities(signals=[SCHEMA], ci_failures=1)
    result, _ = await run_standard(fakes, "run-classify-signal")

    assert result.outcome == RunOutcome.SUCCEEDED  # by the person, after the review
    assert len(fakes.of(CLASSIFY_SIGNALS)) == 1  # once, after CI is green, not after the failed CI
    session = fakes.of(AGENT_STEP)[-1]
    assert (session.stage_id, session.prompt_name) == ("classify", "classify")
    assert "`schema_change`" in session.context
    assert MET["text"] in session.context  # the review's verdict
    (labeled,) = fakes.of(LABEL_CHANGE_SET)
    classification = labeled.change_set.classification
    assert classification.route == "human_review"
    assert classification.reasons == ["changes the database schema: `core/migrations/0009.py`"]
    assert (classification.risk, classification.door) == ("low", "two_way")


async def test_merge_all_merges_a_change_set_routed_to_review_and_mentions_the_owner() -> None:
    fakes = FakeActivities(signals=[SCHEMA])
    result, _ = await run_standard(fakes, "run-merge-all")

    assert (result.outcome, result.outputs[0].state) == (RunOutcome.SUCCEEDED, "merged")
    assert result.outputs[0].data["merge_review"] == "auto_merged"  # what happened: no one reviewed it first
    assert not fakes.of(WAIT_FOR_REVIEW)
    assert not fakes.of(REQUEST_REVIEW)
    (comment,) = fakes.of(POST_COMMENT)
    assert comment.body.startswith(f"@{REPO.split('/')[0]} ")
    assert "`core/migrations/0009.py`" in comment.body  # the reason classify gave


async def test_merge_all_merges_a_change_to_worker_and_names_the_always_review_path() -> None:
    fakes = FakeActivities(changed_paths=["worker/src/fact/worker/app.py", "docs/notes.md"])
    result, _ = await run_standard(fakes, "run-merge-all-worker")

    assert (result.outcome, result.outputs[0].state) == (RunOutcome.SUCCEEDED, "merged")
    (signals,) = fakes.of(CLASSIFY_SIGNALS)
    assert signals.prs == [PR]  # judged by the PR's files on GitHub
    (comment,) = fakes.of(POST_COMMENT)
    assert "`worker/src/fact/worker/app.py`" in comment.body  # among the reasons, by fact's `classify:` paths
    assert "docs/notes.md" not in comment.body


@pytest.mark.parametrize("path", [".railway/railway.py", ".github/workflows/ci.yaml", "scripts/railway_deploy.py"])
async def test_merge_all_waits_for_a_person_on_a_deploy_path(path: str) -> None:
    fakes = FakeActivities(changed_paths=[path, "worker/src/fact/worker/app.py"], pr_state="merged")
    result, _ = await run_standard(fakes, "run-merge-all-deploy")

    assert (result.outcome, result.outputs[0].state) == (RunOutcome.SUCCEEDED, "merged")  # by the person
    assert result.outputs[0].data["merge_review"] == "human_review"
    assert not fakes.of(MERGE_CHANGE_SET)  # fact never merged it
    assert fakes.of(WAIT_FOR_REVIEW)
    (labeled,) = fakes.of(LABEL_CHANGE_SET)
    assert labeled.change_set.classification.route == "human_review"  # `fact:needs-review`
    assert f"`{path}`" in "; ".join(labeled.change_set.classification.reasons)
    (ready,) = [n for n in fakes.of(NOTIFY) if n.notification_type == NotificationType.PRS_READY]
    assert f"`{path}`" in str(ready.model_dump())
    assert not fakes.of(POST_COMMENT)  # no after-merge comment: the review came first


async def test_a_project_without_classify_paths_classifies_by_the_workflows_rules_alone() -> None:
    fakes = FakeActivities(changed_paths=["worker/src/fact/worker/app.py", ".github/workflows/ci.yaml"])
    run = run_input().model_copy(update={"classify": ClassifyPaths()})
    result, _ = await run_standard(fakes, "run-no-project-paths", run)

    assert (result.outcome, result.outputs[0].state) == (RunOutcome.SUCCEEDED, "merged")
    (signals,) = fakes.of(CLASSIFY_SIGNALS)
    assert (signals.always_review_paths, signals.review_before_merge_paths) == ([], [])  # `Standard` names none
    assert not fakes.of(POST_COMMENT)


async def test_merge_all_waits_for_a_person_when_the_signals_cannot_be_read() -> None:
    fakes = FakeActivities(broken=CLASSIFY_SIGNALS, changed_paths=[".railway/railway.py"], pr_state="merged")
    result, _ = await run_standard(fakes, "run-merge-all-unread")

    assert (result.outcome, result.outputs[0].state) == (RunOutcome.SUCCEEDED, "merged")  # by the person
    assert not fakes.of(MERGE_CHANGE_SET)
    assert fakes.of(WAIT_FOR_REVIEW)
    (labeled,) = fakes.of(LABEL_CHANGE_SET)
    assert labeled.change_set.classification.route == "human_review"
    assert not fakes.of(POST_COMMENT)


async def test_merge_all_says_nothing_on_a_change_set_that_needed_no_review() -> None:
    fakes = FakeActivities()
    result, _ = await run_standard(fakes, "run-merge-all-clean")

    assert (result.outcome, result.outputs[0].state) == (RunOutcome.SUCCEEDED, "merged")
    assert not fakes.of(POST_COMMENT)


async def test_a_session_without_an_answer_routes_to_review() -> None:
    fakes = FakeActivities(classify=StepResult(outcome=StepOutcome.FAILED_ERROR, summary="no structured answer"))
    result, _ = await run_standard(fakes, "run-classify-failed")

    assert result.outcome == RunOutcome.SUCCEEDED
    (labeled,) = fakes.of(LABEL_CHANGE_SET)
    assert labeled.change_set.classification.route == "human_review"
    assert labeled.change_set.classification.risk is None


async def test_a_base_sync_that_moves_the_head_classifies_again() -> None:
    fakes = FakeActivities(merge_script=["out_of_date"], merges=True, sync_script=["merged"])
    fakes.classifier = scripted(RATED_HIGH)
    result, _ = await run_standard(fakes, "run-classify-resync")

    assert result.outcome == RunOutcome.SUCCEEDED
    first, second = fakes.of(OPEN_CHANGE_SET)
    assert first.classification is None
    assert second.classification is not None  # the push keeps the `## Review` until it is classified again
    assert second.classification.route == "auto_merge"
    assert len(fakes.of(CLASSIFY_SIGNALS)) == TWICE
    assert [s.input["repos"][0]["head"] for s in fakes.of(SCRIPT_STEP)] == ["abc123", "fix1"]  # the classifier too
    labels = fakes.of(LABEL_CHANGE_SET)
    assert [[pr.head_sha for pr in label.prs] for label in labels] == [["abc123"], ["fix1"]]
    names = [n for n, _ in fakes.calls]
    relabel = len(names) - 1 - names[::-1].index(LABEL_CHANGE_SET)
    assert names.index(MERGE_CHANGE_SET) < relabel < len(names) - 1 - names[::-1].index(MERGE_CHANGE_SET)


async def test_a_base_sync_that_leaves_the_head_keeps_the_classification() -> None:
    fakes = FakeActivities(merge_script=["out_of_date"], merges=True, fix_ci_commits=False)
    result, _ = await run_standard(fakes, "run-classify-repush")

    assert result.outcome == RunOutcome.SUCCEEDED
    assert len(fakes.of(OPEN_CHANGE_SET)) == TWICE
    assert len(fakes.of(CLASSIFY_SIGNALS)) == 1
    assert len(fakes.of(LABEL_CHANGE_SET)) == 1


async def test_merge_all_merges_a_change_set_routed_to_review_again_after_a_base_sync() -> None:
    fakes = FakeActivities(signals=[SCHEMA], merge_script=["out_of_date"], merges=True, sync_script=["merged"])
    result, _ = await run_standard(fakes, "run-merge-all-resync")

    assert (result.outcome, result.outputs[0].state) == (RunOutcome.SUCCEEDED, "merged")
    assert result.outputs[0].data["merge_review"] == "auto_merged"
    assert len(fakes.of(CLASSIFY_SIGNALS)) == TWICE  # the base sync moved the head
    assert len(fakes.of(MERGE_CHANGE_SET)) == TWICE
    assert not fakes.of(WAIT_FOR_REVIEW)
    (comment,) = fakes.of(POST_COMMENT)
    assert "`core/migrations/0009.py`" in comment.body
