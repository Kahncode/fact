"""The stages a `ChangeSet` ends with in the manifest: the wait for review, the merge, and the paths off them."""

from temporalio import workflow

with workflow.unsafe.imports_passed_through():
    from fact.core.enums import StagePlace, StepExecutor
    from fact.sdk.base_sync import RESOLVE_STAGE, SYNC_STAGE
    from fact.sdk.pull_requests import CI_STAGE, MERGE_STAGE
    from fact.sdk.review_wait import REVIEW_REPLY_STAGE, REVIEW_STAGE
    from fact.sdk.stages import ManifestStage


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
