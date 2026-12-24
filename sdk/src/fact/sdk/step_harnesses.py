"""The harness a step's call names (`harness=`): a harness value or a chooser (`fact.sdk.run_machine`), over the step's own."""

import annotationlib
import inspect
from typing import TYPE_CHECKING

from temporalio import workflow

with workflow.unsafe.imports_passed_through():
    from fact.core.harness_spec import Harness
    from fact.sdk.run_machine import HarnessChooser, is_chooser
    from fact.sdk.stages import Stage

if TYPE_CHECKING:
    from fact.sdk.steps import Step


def call_harness(step: Stage, harness: object) -> Harness | HarnessChooser | None:
    """Return the harness a step's call names, or its chooser; None when it names none; else TypeError naming the step."""
    if harness is not None and not isinstance(harness, Harness) and not is_chooser(harness):
        msg = f"{step.id}: `harness` must be a harness value, such as `claude_code()` or `codex()`, not {harness!r}"
        raise TypeError(msg)
    return harness


def takes_harness(step: Step) -> bool:
    """Whether a step's call takes `harness=` (an `Agent`, `Checks` or `ChangeSet`; a `Script` or `Interactive` not)."""
    signature = inspect.signature(step.run_on, annotation_format=annotationlib.Format.FORWARDREF)  # type-only names
    return "harness" in signature.parameters
