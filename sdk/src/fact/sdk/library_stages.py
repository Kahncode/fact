"""
The stages of the framework's own steps, which a workflow's manifest gets without declaring them.

- `RUNNER_STAGES`: preparing the default workspace, before the first stage that needs it or the runner;
- `WORKSPACE_STAGES`: setting it up, before the first stage that needs the workspace, and the checkpoints that push
  its task branches after each step that writes;
- `PLANNING_STAGES`: a planning workflow's (`planning = True`) commit landing its spec work through a PR, after the
  declared stages;
- `ASKING_STAGES`: asking a person and reading the answer, which any agent session may do, and filing the follow-ups
  such a session may leave, at the run's end (`fact.sdk.follow_ups`).

The change set's stages are `ChangeSet`'s (`fact.sdk.change_set_step`).
"""

from temporalio import workflow

with workflow.unsafe.imports_passed_through():
    from fact.core.enums import StepExecutor
    from fact.sdk.asking import ANSWER_STAGE, QUESTION_STAGE
    from fact.sdk.checkpoints import CHECKPOINT_STAGE
    from fact.sdk.follow_ups import FOLLOW_UPS_STAGE
    from fact.sdk.plan_land import LAND_STAGE, MERGE_PLAN_STAGE, PLAN_PR_STAGE
    from fact.sdk.run_workspace import SETUP_STAGE
    from fact.sdk.stages import AnyAgentStepStage, Stage

PREPARE_STAGE = "prepare"  # recorded by the `prepare_workspace` activity itself

RUNNER_STAGES = (
    Stage(
        "Prepare workspace",
        StepExecutor.SHELL,
        id=PREPARE_STAGE,
        description="Makes the run's workspace on the runner, where the steps work.",
    ),
)
WORKSPACE_STAGES = (
    Stage(
        "Set up workspace",
        StepExecutor.SHELL,
        id=SETUP_STAGE,
        description="Runs each repository's setup command, so the steps after it find what they need installed.",
    ),
    # recorded by the `checkpoint` activity, when it pushes
    Stage(
        "Checkpoint",
        StepExecutor.SHELL,
        id=CHECKPOINT_STAGE,
        description="Pushes the work of the step before it to the run's branch, so none is lost.",
        folded=True,
    ),
)
PLANNING_STAGES = (  # a planning commit: its work branches pushed, their PRs opened, checked and merged
    Stage(  # recorded by `land_plan`
        "Push the plan",
        StepExecutor.SHELL,
        id=LAND_STAGE,
        description="Pushes the plan's changes to the chat's work branch when a person commits the plan.",
    ),
    Stage(  # recorded by `open_plan_pr`
        "Open the plan's PR",
        StepExecutor.GITHUB,
        id=PLAN_PR_STAGE,
        description="Opens the PR that brings the committed plan's changes to the default branch.",
    ),
    # recorded by `merge_plan_pr`, the wait for what GitHub's rules require included
    Stage(
        "Merge the plan",
        StepExecutor.GITHUB,
        id=MERGE_PLAN_STAGE,
        description="Merges the plan's PR once GitHub's rules allow it.",
    ),
)
ASKING_STAGES = (
    AnyAgentStepStage(
        "Ask Human",
        StepExecutor.GATE,
        id=QUESTION_STAGE,
        description="Asks a person and waits for the answer, when a step cannot go on without one.",
    ),
    AnyAgentStepStage(
        "Read the answer",
        StepExecutor.AGENT,
        id=ANSWER_STAGE,
        description="Reads what a person replied on the task and decides whether the run can go on.",
    ),
    Stage(  # recorded by `file_follow_ups`
        "File follow-ups",
        StepExecutor.GITHUB,
        id=FOLLOW_UPS_STAGE,
        description="Files what the agents left for later, and the steps only a person can take, when there are any.",
    ),
)
