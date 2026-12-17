"""
The choices a project version's chats offer (`fact.core.chat_choices`), which the worker reports with the version.

Every `Interactive` step declaring `choices`, by workflow and step, each choice as the picker shows it with the secrets
it references (names only). A runner also reports which of those secrets its environment lacks
(`fact.worker.secrets.missing_choice_secrets`): only the default's are required to load the version, so a choice
missing its secret is shown off, naming the secret, instead of refusing the version.
"""

from collections.abc import Iterable

from fact.core.chat_choices import StepChoices, choice_spec
from fact.sdk.base import FactWorkflow
from fact.sdk.check_workflows import workflow_name
from fact.sdk.interactive import Interactive
from fact.sdk.stages import declarations


def version_choices(workflows: Iterable[type[FactWorkflow]]) -> list[StepChoices]:
    """Return every interactive step's choices of the workflows, by workflow and step, the default first."""
    found: list[StepChoices] = []
    for cls in workflows:
        for step in declarations(cls):
            if isinstance(step, Interactive) and step.choices:
                specs = tuple(choice_spec(name, harness) for name, harness in step.choices.items())
                found.append(StepChoices(workflow=workflow_name(cls), step=step.id, choices=specs))
    return found
