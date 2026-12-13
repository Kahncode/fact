"""
The stages of the framework's own steps, which a workflow's manifest gets without declaring them.

- `RUNNER_STAGES`: preparing the default workspace, before the first stage that needs it or the runner;
- `WORKSPACE_STAGES`: setting it up, before the first stage that needs the workspace, and the checkpoints that push
  its task branches after each step that writes;
- `PLANNING_STAGES`: a planning workflow's (`planning = True`) commit landing its spec work through a PR, after the
  workspace's;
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
    from fact.sdk.planning import LAND_STAGE, MERGE_PLAN_STAGE, PLAN_CI_STAGE, PLAN_PR_STAGE
    from fact.sdk.run_workspace import SETUP_STAGE
    from fact.sdk.stages import Stage

PREPARE_STAGE = "prepare"  # recorded by the `prepare_workspace` activity itself

RUNNER_STAGES = (Stage("Prepare workspace", StepExecutor.SHELL, id=PREPARE_STAGE),)
WORKSPACE_STAGES = (
    Stage("Set up workspace", StepExecutor.SHELL, id=SETUP_STAGE),
    Stage(
        "Checkpoint", StepExecutor.SHELL, id=CHECKPOINT_STAGE
    ),  # recorded by the `checkpoint` activity, when it pushes
)
PLANNING_STAGES = (  # a planning commit: its work branches pushed, their PRs opened, checked, waited on and merged
    Stage("Push the plan", StepExecutor.SHELL, id=LAND_STAGE),  # recorded by `land_plan`
    Stage("Open the plan's PR", StepExecutor.GITHUB, id=PLAN_PR_STAGE),  # recorded by `open_plan_pr`
    Stage("Wait for the plan's checks", StepExecutor.GITHUB, id=PLAN_CI_STAGE),  # recorded by `wait_for_ci`
    Stage("Merge the plan", StepExecutor.GITHUB, id=MERGE_PLAN_STAGE),  # recorded by `merge_plan_pr`
)
ASKING_STAGES = (
    Stage("Ask Human", StepExecutor.GATE, id=QUESTION_STAGE),
    Stage("Read the answer", StepExecutor.AGENT, id=ANSWER_STAGE),
    Stage("File follow-ups", StepExecutor.GITHUB, id=FOLLOW_UPS_STAGE),  # recorded by `file_follow_ups`
)
