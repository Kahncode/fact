"""
The stages of the framework's own steps, which a workflow's manifest gets without declaring them.

- `WORKSPACE_STAGES`: preparing and setting up the default workspace, before the first stage that needs it;
- `ASKING_STAGES`: asking a person and reading the answer, which any agent session may do.

The change set's stages are `ChangeSet`'s (`fact.sdk.change_set_step`).
"""

from temporalio import workflow

with workflow.unsafe.imports_passed_through():
    from fact.core.enums import StepKind
    from fact.sdk.asking import ANSWER_STAGE, QUESTION_KIND
    from fact.sdk.run import SETUP_STAGE
    from fact.sdk.stages import Stage

PREPARE_STAGE = "prepare"  # recorded by the `prepare_workspace` activity itself

WORKSPACE_STAGES = (
    Stage("Prepare workspace", StepKind.SHELL, id=PREPARE_STAGE),
    Stage("Set up workspace", StepKind.SHELL, id=SETUP_STAGE),
)
ASKING_STAGES = (
    Stage("Ask a person", StepKind.GATE, id=QUESTION_KIND),
    Stage("Read the answer", StepKind.AGENT, id=ANSWER_STAGE),
)
