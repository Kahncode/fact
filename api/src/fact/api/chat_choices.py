"""
The choices a chat offers, for the composer's model picker (`docs/spec/harnesses.md`, A person picks among the choices).

The worker reports a version's choices with its repositories (`projects.chat_choices`, `fact.core.chat_choices`), and what
each needs of a runner pool with its needs (`fact.api.version_needs`). The API never imports a project's code, so it
reads them there: `chat_choices` lists a step's for the picker, each with why it is off now, and `start_pick` checks the
one a chat's run starts on by the rule the workflow applies (`choice_refusal`): an unknown choice, one no pool of the
project can run (`off_choices`), and once the chat started one on another harness. A new chat starts on the first
declared one a pool can run; when none can, `ChatChoices.blocked` says what is missing and the chat cannot start.
"""

from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

from fact.api.planning_sessions import latest_draft
from fact.core.chat_choices import ChoiceSpec, StepChoices, choice_refusal
from fact.core.harness_needs import Needs, WorkflowNeeds
from fact.core.models import Project
from fact.core.pool_choice import fits, missing_text, runner_hold, serves
from fact.core.scheduler import PoolLoad
from fastapi import HTTPException, status
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy.ext.asyncio import AsyncSession


class ChoiceOut(BaseModel):
    name: str  # what the step's code calls it: "Opus"
    label: str  # its harness's: "Claude Code", the menu's group
    icon: str | None = None  # its harness's icon by name (`claude`, `openai`); None: the generic one
    default: bool = False  # a new chat starts on it: the first a pool can run
    off: str | None = None  # why it cannot be picked now: no runner pool can run it, another harness once started


class ChatChoices(BaseModel):
    """A chat's choices for its picker; `step` None: it offers none, and the composer shows no picker."""

    step: str | None = None
    choices: list[ChoiceOut] = Field(default_factory=list)
    pick: str | None = None  # the choice it runs on, or starts on: the default for a new chat
    blocked: str | None = None  # why a new chat cannot start: no runner pool can run any of them, nor its workflow
    started: bool = False  # it runs on `pick`'s harness: a choice on another one is for a new chat only


def reported(project: Project) -> list[StepChoices]:
    """Return the choices the project's last loaded version declares; none when unreported or unreadable."""
    try:
        return [StepChoices.model_validate(each) for each in project.chat_choices or []]
    except ValidationError:
        return []


def step_choices(project: Project, workflow: str, step: str | None = None) -> StepChoices | None:
    """Return the choices of `workflow`'s step `step` (None: its first step offering any), else None."""
    return next(
        (s for s in reported(project) if s.workflow == workflow and (step is None or s.step == step)),
        None,
    )


def lacking(pools: Sequence[PoolLoad], needs: Needs) -> str | None:
    """Say why no pool a runner serves can run what needs `needs`; None when one can, or when none is served at all."""
    served = [p for p in pools if serves(p)]
    if not served or any(fits(p, needs) for p in served):
        return None  # with none served, what each could run is not known
    # one with no runner connected may have it once one is
    return next((runner_hold(p) for p in pools if fits(p, needs)), None) or missing_text(pools, needs)


def off_choices(step: StepChoices, known: WorkflowNeeds, pools: Sequence[PoolLoad]) -> dict[str, str]:
    """Return, by name, why no pool of the project can run each choice of the step; those one can are left out."""
    found = {c.name: lacking(pools, known.of(c.name)) for c in step.choices}
    return {name: why for name, why in found.items() if why is not None}


def _first_open(step: StepChoices, off: dict[str, str]) -> str | None:
    return next((c.name for c in step.choices if c.name not in off), None)


def _any_choice(step: StepChoices, known: WorkflowNeeds) -> Needs:
    """Return what a chat on whichever choice needs: one of their harnesses."""
    options = tuple(option for c in step.choices if (option := known.choices.get(c.name)) is not None)
    return (*known.sessions, options) if options else known.sessions


def _started_on(step: StepChoices, pick: str | None) -> ChoiceSpec | None:
    """Return the choice a started chat runs on (`pick`); None for a chat not started."""
    return next((c for c in step.choices if c.name == pick), None)


def chat_choices(
    step: StepChoices | None, known: WorkflowNeeds, pools: Sequence[PoolLoad], pick: str | None, *, started: bool
) -> ChatChoices:
    """Return the step's choices for the picker of a chat on `pick` (None: the default), each off with its reason."""
    if step is None:
        return ChatChoices(blocked=None if started else lacking(pools, known.of()))
    off = off_choices(step, known, pools)
    default = _first_open(step, off)
    pick = pick if any(c.name == pick for c in step.choices) else default or step.choices[0].name
    on = _started_on(step, pick) if started else None
    choices = [
        ChoiceOut(
            name=c.name,
            label=c.label,
            icon=c.icon,
            default=c.name == default,
            off=None if started and c.name == pick else choice_refusal(step.choices, c.name, off=off, started=on),
        )
        for c in step.choices
    ]
    blocked = lacking(pools, _any_choice(step, known)) if default is None and not started else None
    return ChatChoices(step=step.step, choices=choices, pick=pick, blocked=blocked, started=started)


@dataclass(frozen=True)
class StartPick:
    """The choice a chat's run starts on, and what the run then needs of a pool."""

    needs: Needs
    choice: str | None = None  # None: its workflow offers none
    fields: dict[str, Any] = field(default_factory=dict)  # the `RunInput` fields: `choice`, `choices_off`


async def start_pick(  # noqa: PLR0913, PLR0917 - the start's facts
    session: AsyncSession,
    project: Project,
    known: WorkflowNeeds,
    task_key: str,
    choice: str | None,
    pools: Sequence[PoolLoad],
) -> StartPick:
    """
    Return the choice a chat's run starts on: `choice`, else its draft's, else the first a pool can run.

    A resumed draft whose agent session was saved runs on its harness: a `choice` on another one is refused (409), as an
    unknown one and one no pool can run. A workflow offering no choice takes none.
    """
    step = step_choices(project, known.workflow)
    if step is None:
        if choice is not None:
            raise HTTPException(status.HTTP_409_CONFLICT, "This chat offers no choice of model")
        return StartPick(known.of())
    draft = await latest_draft(session, project.id, task_key)
    saved = draft.saved if draft is not None else None
    on = (saved.choice or step.choices[0].name) if saved is not None and saved.stage_id == step.step else None
    off = off_choices(step, known, pools)
    if choice is not None:
        started = _started_on(step, on) if on is not None else None
        if (problem := choice_refusal(step.choices, choice, off=off, started=started)) is not None:
            raise HTTPException(status.HTTP_409_CONFLICT, problem)
    elif on is None:
        choice = _first_open(step, off)
    runs_on = choice or on
    needs = known.of(runs_on) if runs_on is not None else _any_choice(step, known)
    return StartPick(needs, runs_on, {"choice": choice, "choices_off": off})
