"""
The choices a chat offers (`docs/spec/harnesses.md`, A person picks among the choices a chat offers).

An `Interactive` step may offer several harnesses by name (`Interactive(choices={"Opus": opus, ...})`), in the order a
new chat prefers them. The worker reports each version's (`StepChoices`, with `ChoiceSpec` per choice: how it is shown and the harness
command that says which choices share a session) when it records the version with the API, and what each choice needs of
a pool with the version's needs (`fact.core.harness_needs.WorkflowNeeds.choices`). The API serves them to the composer's
picker and tells a run which no pool can run (`RunInput.choices_off`); the workflow and the API refuse a pick by the same
rule (`choice_refusal`): an unknown choice, one no pool can run, and once the chat started one on another harness, which
cannot resume its session.
"""

from collections.abc import Mapping, Sequence

from fact.core.harness_spec import ICON_NAME, Harness
from pydantic import BaseModel, ConfigDict, Field

MAX_CHOICES = 20  # of one step
MAX_STEPS = 100  # with choices, in one version


class ChoiceSpec(BaseModel):
    """One choice of a step: its `name`, its harness's `label` and `icon`, and its `command`."""

    model_config = ConfigDict(frozen=True)

    name: str = Field(min_length=1, max_length=100)
    label: str = Field(max_length=100)
    icon: str | None = Field(default=None, pattern=ICON_NAME)
    command: tuple[str, ...] = Field(min_length=1)  # equal commands: the same harness, which resumes the session


class StepChoices(BaseModel):
    """An interactive step's choices, by `workflow` and `step`, in the order a new chat prefers them."""

    model_config = ConfigDict(frozen=True)

    workflow: str = Field(max_length=100)
    step: str = Field(max_length=100)
    choices: tuple[ChoiceSpec, ...] = Field(min_length=1, max_length=MAX_CHOICES)


def choice_spec(name: str, harness: Harness) -> ChoiceSpec:
    """Return how choice `name`, on `harness`, is reported and checked."""
    return ChoiceSpec(name=name, label=harness.shown_as, icon=harness.icon, command=harness.command)


def other_harness_text(started: ChoiceSpec) -> str:
    """Say why a choice on another harness is off once the chat started on `started`'s."""
    return f"New chat only: this one runs on {started.label}"


def choice_refusal(
    choices: Sequence[ChoiceSpec],
    name: str,
    *,
    off: Mapping[str, str],
    started: ChoiceSpec | None = None,
) -> str | None:
    """
    Say why `name` cannot be picked; None when it can.

    `off`: by choice, why no runner pool can run it. `started`: the choice the chat runs on once it started (None: a new
    chat, where every choice a pool can run is open).
    """
    found = next((c for c in choices if c.name == name), None)
    if found is None:
        return f"{name!r} is not a choice of this chat: one of {', '.join(c.name for c in choices)}"
    if started is not None and found.command != started.command:
        return other_harness_text(started)
    return off.get(name)
