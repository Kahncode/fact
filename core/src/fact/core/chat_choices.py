"""
The choices a chat offers (`docs/spec/harnesses.md`, A person picks among the choices a chat offers).

An `Interactive` step may offer several harnesses by name (`Interactive(choices={"Opus": opus, ...})`), the first the
default. The worker reports each version's (`StepChoices`, with `ChoiceSpec` per choice: how it is shown, the harness
command that says which choices share a session, the secrets it references, names only) when it records the version
with the API, and a runner the names of those secrets it lacks. The API serves them to the composer's picker and
passes the missing names to a run (`RunInput.choices_missing`); the workflow and the API refuse a pick by the same rule
(`choice_refusal`): an unknown choice, one whose secret the runner lacks, and once the chat started one on another
harness, which cannot resume its session.
"""

from collections.abc import Mapping, Sequence

from fact.core.harness_spec import ICON_NAME, Harness
from pydantic import BaseModel, ConfigDict, Field

MAX_CHOICES = 20  # of one step
MAX_STEPS = 100  # with choices, in one version


class ChoiceSpec(BaseModel):
    """One choice of a step: its `name`, its harness's `label` and `icon`, its `command` and the `secrets` it needs."""

    model_config = ConfigDict(frozen=True)

    name: str = Field(min_length=1, max_length=100)
    label: str = Field(max_length=100)
    icon: str | None = Field(default=None, pattern=ICON_NAME)
    command: tuple[str, ...] = Field(min_length=1)  # equal commands: the same harness, which resumes the session
    secrets: tuple[str, ...] = ()  # the secret names it references, sorted


class StepChoices(BaseModel):
    """An interactive step's choices, by `workflow` and `step`: the first is the default."""

    model_config = ConfigDict(frozen=True)

    workflow: str = Field(max_length=100)
    step: str = Field(max_length=100)
    choices: tuple[ChoiceSpec, ...] = Field(min_length=1, max_length=MAX_CHOICES)


def choice_spec(name: str, harness: Harness) -> ChoiceSpec:
    """Return how choice `name`, on `harness`, is reported and checked."""
    return ChoiceSpec(
        name=name,
        label=harness.shown_as,
        icon=harness.icon,
        command=harness.command,
        secrets=tuple(harness.secret_names()),
    )


def missing_by_choice(choices: Sequence[ChoiceSpec], lacking: Sequence[str]) -> dict[str, list[str]]:
    """Return, by choice name, the secrets of each choice in `lacking` (the runner does not set them); only those."""
    gone = set(lacking)
    return {c.name: [s for s in c.secrets if s in gone] for c in choices if gone.intersection(c.secrets)}


def missing_text(names: Sequence[str]) -> str:
    """Say which secrets the runner lacks: "CODEX_API_KEY is not set on the runner"."""
    verb = "is" if len(names) == 1 else "are"
    return f"{', '.join(names)} {verb} not set on the runner"


def other_harness_text(started: ChoiceSpec) -> str:
    """Say why a choice on another harness is off once the chat started on `started`'s."""
    return f"New chat only: this one runs on {started.label}"


def choice_refusal(
    choices: Sequence[ChoiceSpec],
    name: str,
    *,
    missing: Mapping[str, Sequence[str]],
    started: ChoiceSpec | None = None,
) -> str | None:
    """
    Say why `name` cannot be picked; None when it can.

    `missing`: by choice, the secrets the runner lacks (`missing_by_choice`). `started`: the choice the chat runs on once
    it started (None: a new chat, where every choice is open but those missing a secret).
    """
    found = next((c for c in choices if c.name == name), None)
    if found is None:
        return f"{name!r} is not a choice of this chat: one of {', '.join(c.name for c in choices)}"
    if started is not None and found.command != started.command:
        return other_harness_text(started)
    if lacking := missing.get(name):
        return missing_text(lacking)
    return None
