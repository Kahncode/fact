"""
The choices a chat offers, for the composer's model picker (`docs/spec/harnesses.md`, A person picks among the choices).

The worker reports a version's choices with its repositories (`projects.chat_choices`, `fact.core.chat_choices`), and a
runner the secrets of theirs it lacks (`projects.choices_missing`, names only). The API never imports a project's code,
so it reads them there: `chat_choices` lists a step's for the picker (each with why it is off now), and `refuse_pick`
refuses a pick by the rule the workflow applies (`choice_refusal`): an unknown choice, one missing a secret, and once
the chat started one on another harness.
"""

from typing import Any

from fact.api.planning_sessions import latest_draft
from fact.core.chat_choices import ChoiceSpec, StepChoices, choice_refusal, missing_by_choice
from fact.core.models import Project
from fastapi import HTTPException, status
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession


class ChoiceOut(BaseModel):
    name: str  # what the step's code calls it: "Opus"
    label: str  # its harness's: "Claude Code", the menu's group
    icon: str | None = None  # its harness's icon by name (`claude`, `openai`); None: the generic one
    default: bool = False  # the first: a new chat starts on it
    off: str | None = None  # why it cannot be picked now: a secret the runner lacks, another harness once started


class ChatChoices(BaseModel):
    """A chat's choices for its picker; `step` None: it offers none, and the composer shows no picker."""

    step: str | None = None
    choices: list[ChoiceOut] = Field(default_factory=list)
    pick: str | None = None  # the choice it runs on, or starts on: the default for a new chat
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


def missing(project: Project, step: StepChoices) -> dict[str, list[str]]:
    """Return, by choice, the secrets of the step's choices the project's runner reported lacking."""
    return missing_by_choice(step.choices, [str(name) for name in project.choices_missing or []])


def _started_on(step: StepChoices, pick: str | None) -> ChoiceSpec | None:
    """Return the choice a started chat runs on (`pick`); None for a chat not started."""
    return next((c for c in step.choices if c.name == pick), None)


def chat_choices(project: Project, step: StepChoices | None, pick: str | None, *, started: bool) -> ChatChoices:
    """Return the step's choices for the picker of a chat on `pick` (None: the default), each off with its reason."""
    if step is None:
        return ChatChoices()
    pick = pick if any(c.name == pick for c in step.choices) else step.choices[0].name
    lacking, on = missing(project, step), _started_on(step, pick) if started else None
    choices = [
        ChoiceOut(
            name=c.name,
            label=c.label,
            icon=c.icon,
            default=i == 0,
            off=None if c.name == pick else choice_refusal(step.choices, c.name, missing=lacking, started=on),
        )
        for i, c in enumerate(step.choices)
    ]
    return ChatChoices(step=step.step, choices=choices, pick=pick, started=started)


def refuse_pick(project: Project, step: StepChoices | None, name: str, *, on: str | None = None) -> None:
    """Refuse (409, with the reason) a pick of `name`; `on`: the choice a started chat runs on, None for a new one."""
    if step is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "This chat offers no choice of model")
    started = _started_on(step, on) if on is not None else None
    if (problem := choice_refusal(step.choices, name, missing=missing(project, step), started=started)) is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, problem)


async def start_pick(
    session: AsyncSession, project_name: str, workflow: str, task_key: str, choice: str | None
) -> dict[str, Any]:
    """
    Check the pick a chat's run starts with; return its `RunInput` fields (`choice`, `choices_missing`).

    A resumed draft whose agent session was saved runs on its harness: a pick on another one is refused (409), as an
    unknown one and one whose secret the runner lacks. A workflow offering no choice takes none.
    """
    project = await session.scalar(select(Project).where(Project.name == project_name))
    step = step_choices(project, workflow) if project is not None else None
    if project is None or step is None:
        if choice is not None:
            refuse_pick(Project(), None, choice)
        return {}
    if choice is not None:
        draft = await latest_draft(session, project.id, task_key)
        saved = draft.saved if draft is not None else None
        on = (saved.choice or step.choices[0].name) if saved is not None and saved.stage_id == step.step else None
        refuse_pick(project, step, choice, on=on)
    lacking = {n: m for s in reported(project) if s.workflow == workflow for n, m in missing(project, s).items()}
    return {"choice": choice, "choices_missing": lacking}
