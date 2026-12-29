"""The stages a `Checks` step adds to the manifest: one per check, then the framework's check of a changed `.fact/`."""

from collections.abc import Mapping, Sequence
from dataclasses import replace

from temporalio import workflow

with workflow.unsafe.imports_passed_through():
    from fact.core.enums import StagePlace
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
    """
    Return a stage per check, each with `own`'s executor, loop and place; without a check, `own` alone.

    The framework's `fact_check` comes last, `hidden_until_started` since most changes leave `.fact/` alone: an
    alternative path under the last check (`fact.sdk.stages.derive_manifest`), unless the checks are folded.
    """
    if not checks:
        return described([own], descriptions, {own.id: OWN})
    names = dict.fromkeys((*checks, FACT_CHECK))
    stages = [replace(own, id=name, label=LABELS.get(name, name), description=None) for name in names]
    if own.place == StagePlace.MAIN_PATH:
        stages[-1] = replace(stages[-1], place=StagePlace.ALTERNATIVE_PATH, hidden_until_started=True)
    return described(stages, descriptions, DESCRIPTIONS)
