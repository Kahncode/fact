"""
The stages of the framework's own steps, which a workflow's manifest gets without declaring them.

- `RUNNER_STAGES`: preparing the default workspace, before the first stage that needs it or the runner;
- `WORKSPACE_STAGES`: setting it up, before the first stage that needs the workspace, and the checkpoints that push
  its task branches after each step that writes;
- `ASKING_STAGES`: asking a person and reading the answer, which any agent session may do.

The change set's stages are `ChangeSet`'s (`fact.sdk.change_set_step`).
"""

from temporalio import workflow

with workflow.unsafe.imports_passed_through():
    from fact.core.enums import StepExecutor
    from fact.sdk.asking import ANSWER_STAGE, QUESTION_STAGE
    from fact.sdk.checkpoints import CHECKPOINT_STAGE
    from fact.sdk.run import SETUP_STAGE
    from fact.sdk.stages import Stage

PREPARE_STAGE = "prepare"  # recorded by the `prepare_workspace` activity itself

RUNNER_STAGES = (Stage("Prepare workspace", StepExecutor.SHELL, id=PREPARE_STAGE),)
WORKSPACE_STAGES = (
    Stage("Set up workspace", StepExecutor.SHELL, id=SETUP_STAGE),
    Stage(
        "Checkpoint", StepExecutor.SHELL, id=CHECKPOINT_STAGE
    ),  # recorded by the `checkpoint` activity, when it pushes
)
ASKING_STAGES = (
    Stage("Ask Human", StepExecutor.GATE, id=QUESTION_STAGE),
    Stage("Read the answer", StepExecutor.AGENT, id=ANSWER_STAGE),
)
