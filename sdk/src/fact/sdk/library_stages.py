"""
The stages of the framework's own steps, which a workflow's manifest gets without declaring them.

- `WORKSPACE_STAGES`: preparing and setting up the default workspace, before the first stage that needs it;
- `ASKING_STAGES`: asking a person and reading the answer, which any agent session may do;
- `change_set_stages`: opening the PRs, CI, classify, the base sync and review, until `ChangeSet` declares them.
"""

from temporalio import workflow

with workflow.unsafe.imports_passed_through():
    from fact.core.enums import StepKind
    from fact.sdk.asking import ANSWER_STAGE, QUESTION_KIND
    from fact.sdk.base_sync import RESOLVE_STAGE, SYNC_STAGE
    from fact.sdk.classify import CLASSIFY_STAGE, LABEL_STAGE
    from fact.sdk.pull_requests import CI_STAGE, FIX_CI_STAGE, OPEN_PR_STAGE
    from fact.sdk.review_wait import REVIEW_REPLY_STAGE, REVIEW_STAGE
    from fact.sdk.run import SETUP_STAGE
    from fact.sdk.stages import Stage, StageGroup

PREPARE_STAGE = "prepare"  # recorded by the `prepare_workspace` activity itself

WORKSPACE_STAGES = (
    Stage("Prepare workspace", StepKind.SHELL, id=PREPARE_STAGE),
    Stage("Set up workspace", StepKind.SHELL, id=SETUP_STAGE),
)
ASKING_STAGES = (
    Stage("Ask a person", StepKind.GATE, id=QUESTION_KIND),
    Stage("Read the answer", StepKind.AGENT, id=ANSWER_STAGE),
)


def change_set_stages(rework: Stage) -> StageGroup:
    """Declare the change set's stages; a review asking for changes loops back to `rework` (the implement stage)."""
    return StageGroup(
        [
            Stage("Open PR", StepKind.GITHUB, id=OPEN_PR_STAGE),
            Stage("Wait for CI", StepKind.GITHUB, loops_to=FIX_CI_STAGE, id=CI_STAGE),
            Stage("Fix CI", StepKind.AGENT, loops_to=OPEN_PR_STAGE, id=FIX_CI_STAGE),
            Stage("Classify", StepKind.AGENT, id=CLASSIFY_STAGE),
            Stage("Label PRs", StepKind.GITHUB, id=LABEL_STAGE),
            Stage("Merge base branch", StepKind.SHELL, id=SYNC_STAGE),
            Stage("Resolve conflicts", StepKind.AGENT, loops_to=SYNC_STAGE, id=RESOLVE_STAGE),
            Stage("Wait for review", StepKind.GATE, id=REVIEW_STAGE),
            Stage("Reply to review", StepKind.AGENT, loops_to=rework, id=REVIEW_REPLY_STAGE),
        ]
    )
