"""
An `Interactive` step's choices (`docs/spec/harnesses.md`, A person picks among the choices a chat offers).

`Interactive(choices={"Opus": opus, "Sonnet": sonnet, "GPT": codex()})` offers the person several harnesses by name,
the first a runner pool can run the default. The pick goes with a message (`SessionAction.choice`, a queued one keeps its own) and applies
from that message's turn; the chat's first pick comes with the run (`RunInput.choice`), else the resumed draft's
(`SavedSession.choice`), else the default. A pick on another harness than the session's is refused (a harness cannot
resume another's session), as is one no runner pool can run (`RunInput.choices_off`) and an unknown one:
`fact.core.chat_choices.choice_refusal`, the API's rule too.
"""

from collections.abc import Mapping
from typing import TYPE_CHECKING, Any

from temporalio import workflow

with workflow.unsafe.imports_passed_through():
    from fact.core.chat_choices import ChoiceSpec, choice_refusal, choice_spec
    from fact.core.harness_spec import Harness
    from fact.core.types import RunInput

if TYPE_CHECKING:
    from fact.sdk.interactive_session import Interactive
    from fact.sdk.run_machine import HarnessChooser


def checked_choices(
    label: str, choices: Mapping[str, Harness] | None, harness: Harness | HarnessChooser | None
) -> dict[str, Harness]:
    """Return an `Interactive` step's choices, as given; `TypeError` for a bad one, or one given with `harness`."""
    if choices is None:
        return {}
    if harness is not None:
        msg = f"Interactive {label!r}: give `choices` or `harness`, not both: the first choice is the default"
        raise TypeError(msg)
    if not isinstance(choices, Mapping) or not choices:
        msg = f"Interactive {label!r}: `choices` names harnesses, such as {{'Opus': claude_code(model='opus')}}"
        raise TypeError(msg)
    for name, value in choices.items():
        if not isinstance(name, str) or not name.strip() or len(name) > 100:  # noqa: PLR2004 - `ChoiceSpec.name`'s
            msg = f"Interactive {label!r}: each choice's name is a short text, such as 'Opus', not {name!r}"
            raise TypeError(msg)
        if not isinstance(value, Harness):
            msg = f"Interactive {label!r}: choice {name!r} must be a harness value, such as `claude_code()`"
            raise TypeError(msg)
    return dict(choices)


def specs(step: Interactive[Any]) -> list[ChoiceSpec]:
    """Return the step's choices as the API and `choice_refusal` take them, the default first."""
    return [choice_spec(name, harness) for name, harness in step.choices.items()]


def pick_refusal(step: Interactive[Any], name: str, current: str | None, run: RunInput) -> str | None:
    """Say why the person cannot pick `name` in the chat running on `current` now; None when they can."""
    if not step.choices:
        return f"{step.id} offers no choice of model"
    choices = specs(step)
    started = next((c for c in choices if c.name == current), None)
    return choice_refusal(choices, name, off=run.choices_off, started=started)


def opening_choice(step: Interactive[Any], run: RunInput) -> str | None:
    """
    Return the choice the run's first turn runs on: None for a step without choices.

    The run's pick (`RunInput.choice`), unless it is refused; else the resumed draft's (`SavedSession.choice`); else the
    default. A draft that saved its session keeps its harness: a pick on another one is refused and the draft's stays.
    """
    if not step.choices:
        return None
    default = next(iter(step.choices))
    saved = run.resumed_session
    drafted = saved.choice if saved is not None and saved.stage_id == step.id else None
    current = drafted if drafted in step.choices else None
    if run.choice is not None and run.choice in step.choices:
        choices = specs(step)
        started = next((c for c in choices if c.name == current), None)
        if choice_refusal(choices, run.choice, off=run.choices_off, started=started) is None:
            return run.choice
    return current or default
