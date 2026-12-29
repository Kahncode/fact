"""A `ChangeSet`'s stages in the manifest: what each does, and those it ends with, from the wait for review on."""

from temporalio import workflow

with workflow.unsafe.imports_passed_through():
    from fact.core.enums import StagePlace, StepExecutor
    from fact.sdk.base_sync import RESOLVE_STAGE, SYNC_STAGE
    from fact.sdk.ci_reruns import RERUN_STAGE
    from fact.sdk.classifier import CLASSIFIER_STAGE
    from fact.sdk.classify import CLASSIFY_STAGE, LABEL_STAGE
    from fact.sdk.pull_requests import CI_STAGE, FIX_CI_STAGE, MERGE_STAGE, OPEN_PR_STAGE, PUSH_STAGE
    from fact.sdk.redescribe import REDESCRIBE_STAGE
    from fact.sdk.review_wait import REVIEW_REPLY_STAGE, REVIEW_STAGE
    from fact.sdk.stages import ManifestStage

DESCRIBE_STAGE = "describe"  # the stage of a `Script` filling the `describe` slot, unless it is declared itself
# what each stage does, for the ones whose declaration does not say (an inline agent or script of a slot included)
DESCRIPTIONS = {
    DESCRIBE_STAGE: "Writes the PR's title and description.",
    PUSH_STAGE: "Pushes the change to the run's branch, just before its PR opens or is updated.",
    OPEN_PR_STAGE: "Pushes the change and opens the PR, or updates the one already open.",
    CI_STAGE: "Waits for the PR's CI to finish on GitHub.",
    FIX_CI_STAGE: "Fixes the change when CI fails.",
    RERUN_STAGE: "Runs the failed CI jobs again when the cause is temporary and not the change.",
    REDESCRIBE_STAGE: "Writes the PR's title and description again from the final change, once CI is green.",
    CLASSIFIER_STAGE: "Asks a decision model whether the change needs a person's review, to compare its answer with the LLM's. It decides nothing.",
    CLASSIFY_STAGE: "Asks an LLM whether the change needs a person's review. Its answer decides, with the project's rules.",
    LABEL_STAGE: "Labels the PR with what Classify decided.",
    REVIEW_STAGE: "Waits for a person to review the PR on GitHub, when the change needs one.",
    REVIEW_REPLY_STAGE: "Answers a review on the PR and decides whether the change needs more work.",
    MERGE_STAGE: "Merges the PR on GitHub once CI is green and any review it needs is approved.",
    SYNC_STAGE: "Brings the latest base branch into the change, at the start of a run that resumes a branch behind it, or when GitHub says the PR conflicts or is out of date.",
    RESOLVE_STAGE: "Resolves the conflicts when the base branch does not merge cleanly.",
}


def merge_stages(rework: str | None) -> list[ManifestStage]:
    """
    Return the wait for review and the merge, both on the main path under every `on_green`, and the paths off them.

    fact merges an approved PR too, so `merge` follows the wait. The base is taken only when GitHub refuses a merge as
    out of date, or reports a conflict while CI is awaited: `sync_base` and `resolve_conflicts` leave from `merge`, and
    go back to CI. A review reply goes back past the change set, to `rework`: it has no stage near it to return to.
    """
    alternative, agent = StagePlace.ALTERNATIVE_PATH, StepExecutor.AGENT
    return [
        ManifestStage(REVIEW_STAGE, "Wait for review", StepExecutor.GATE),
        ManifestStage(REVIEW_REPLY_STAGE, "Reply to review", agent, rework, alternative, leaves_from=REVIEW_STAGE),
        ManifestStage(MERGE_STAGE, "Merge", StepExecutor.GITHUB),
        ManifestStage(
            SYNC_STAGE,
            "Merge base branch",
            StepExecutor.SHELL,
            None,
            alternative,
            leaves_from=MERGE_STAGE,
            returns_to=CI_STAGE,
        ),
        ManifestStage(
            RESOLVE_STAGE,
            "Resolve conflicts",
            agent,
            SYNC_STAGE,
            alternative,
            leaves_from=MERGE_STAGE,
            returns_to=CI_STAGE,
        ),
    ]
