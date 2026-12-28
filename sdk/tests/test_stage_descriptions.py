"""A stage's description: from its declaration, else the framework's for the stages the framework declares."""

import pytest
from fact.core.stage_manifest_models import shape_hash
from fact.sdk import (
    Agent,
    ChangeDescription,
    ChangeSet,
    ChangeSetFacts,
    Checks,
    ClassifierAnswer,
    ClassifierInput,
    Interactive,
    PRDescription,
    Proposal,
    Script,
    Stage,
    StepExecutor,
)
from fact.sdk.base import FactWorkflow


def _descriptions(workflow_class: type[FactWorkflow]) -> dict[str, str | None]:
    return {stage["id"]: stage["description"] for stage in workflow_class.manifest()}


def test_each_declaration_carries_its_description() -> None:
    class Described(FactWorkflow):
        approve = Stage("Approve", StepExecutor.GATE, description="Asks for the go.")
        talk = Interactive("Talk", output=Proposal, description="Talks it through.")
        build = Agent("Build", description="Builds it.")
        tidy = Script("Tidy", run=["tidy"], description="Tidies it.")
        checks = Checks(["lint", "test"], fix=build, descriptions={"test": "Runs the browser tests."})
        scripted = Checks(fix=build, script=Script("Smoke", run=["smoke"], description="Starts the app once."))
        ship = ChangeSet(
            ci_fix=Agent("Fix CI", description="Fixes the deploy."), descriptions={"merge": "Ships it to the store."}
        )

    found = _descriptions(Described)
    assert {stage: found[stage] for stage in ("approve", "talk", "build", "tidy", "test", "scripted")} == {
        "approve": "Asks for the go.",
        "talk": "Talks it through.",
        "build": "Builds it.",
        "tidy": "Tidies it.",
        "test": "Runs the browser tests.",
        "scripted": "Starts the app once.",
    }
    assert (found["fix_ci"], found["merge"]) == ("Fixes the deploy.", "Ships it to the store.")


def test_the_frameworks_stages_are_described_and_a_projects_own_may_not_be() -> None:
    class Everything(FactWorkflow):
        planning = True
        write = Agent("Write", description="Writes it.")
        checks = Checks(["lint", "test", "build"], fix=write)
        ship = ChangeSet(
            describe=Script("Describe", run=["describe"], input=ChangeSetFacts, output=PRDescription),
            redescribe=Agent("Describe again", answer=ChangeDescription, ask=False, writes=False),
            classifier=Script("Rate", run=["rate"], input=ClassifierInput, output=ClassifierAnswer, workspace=False),
        )

    class Bare(FactWorkflow):
        write = Agent("Write")

    assert [stage for stage, text in _descriptions(Everything).items() if not text] == []
    assert _descriptions(Bare)["write"] is None


def test_a_description_of_a_stage_the_step_does_not_have_is_refused() -> None:
    with pytest.raises(ValueError, match="deploy"):
        ChangeSet(descriptions={"deploy": "Deploys it."}).entries()


def test_a_description_makes_no_new_workflow_version() -> None:
    class Before(FactWorkflow):
        build = Agent("Build")
        checks = Checks(["test"], fix=build)

    class After(FactWorkflow):
        build = Agent("Build", description="Builds it.")
        checks = Checks(["test"], fix=build, descriptions={"test": "Runs the tests."})

    assert Before.manifest() != After.manifest()
    assert shape_hash(Before.manifest()) == shape_hash(After.manifest())
