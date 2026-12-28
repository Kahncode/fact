"""The stages a `Checks` step adds to the manifest: one per check, then the framework's check of a changed `.fact/`."""

from collections.abc import Mapping, Sequence

from temporalio import workflow

with workflow.unsafe.imports_passed_through():
    from fact.core.fact_check import FACT_CHECK
    from fact.core.step_inputs import Check
    from fact.sdk.stages import ManifestStage, described

LABELS: dict[Check, str] = {"lint": "Lint", "test": "Test", "build": "Build", FACT_CHECK: "Check .fact/"}
DESCRIPTIONS: dict[str, str] = {
    "lint": "Runs the repository's lint command and commits what it can fix by itself.",
    "test": "Runs the repository's test command on the change.",
    "build": "Runs the repository's build command on the change.",
    FACT_CHECK: "Checks that fact can still load the workflows and settings this run changed.",
}
OWN = "Runs the workflow's checks on the change."  # a `run` slot's or a `Script`'s single stage, given no text


def check_stages(own: ManifestStage, checks: Sequence[Check], descriptions: Mapping[str, str]) -> list[ManifestStage]:
    """Return a stage per check and `fact_check`, each with `own`'s executor and loop; without a check, `own` alone."""
    if not checks:
        return described([own], descriptions, {own.id: OWN})
    names = dict.fromkeys((*checks, FACT_CHECK))
    stages = [ManifestStage(name, LABELS.get(name, name), own.executor, own.loops_to) for name in names]
    return described(stages, descriptions, DESCRIPTIONS)
