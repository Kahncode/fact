"""
The choices a project version's chats offer (`fact.core.chat_choices`), which the worker reports with the version.

Every `Interactive` step declaring `choices`, by workflow and step, each choice as the picker shows it. What each needs
of a runner pool is reported apart (`fact.worker.version_needs`): a choice no pool can run is shown off.
"""

from collections.abc import Iterable

from fact.core.chat_choices import StepChoices, choice_spec
from fact.sdk.base import FactWorkflow
from fact.sdk.check_workflows import workflow_name
from fact.sdk.interactive import Interactive
from fact.sdk.stages import declarations


def version_choices(workflows: Iterable[type[FactWorkflow]]) -> list[StepChoices]:
    """Return every interactive step's choices of the workflows, by workflow and step, as it lists them."""
    found: list[StepChoices] = []
    for cls in workflows:
        for step in declarations(cls):
            if isinstance(step, Interactive) and step.choices:
                specs = tuple(choice_spec(name, harness) for name, harness in step.choices.items())
                found.append(StepChoices(workflow=workflow_name(cls), step=step.id, choices=specs))
    return found
