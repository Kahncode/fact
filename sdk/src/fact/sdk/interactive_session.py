"""The `Interactive` step type (run by `fact.sdk.interactive`), the state of the one a run is in, and its refusals."""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from pydantic import BaseModel
from temporalio import workflow

with workflow.unsafe.imports_passed_through():
    from fact.core.enums import StepExecutor
    from fact.core.gates import SessionAction, SessionActionType, SessionState, SessionStatus
    from fact.core.harness_spec import Harness
    from fact.sdk.interactive_turns import commit_refusal, edit_refusal
    from fact.sdk.steps import Step

if TYPE_CHECKING:
    from fact.sdk.run import Run

type Apply[O: BaseModel] = Callable[[O], Awaitable[object]]
type Commit[O: BaseModel] = Callable[[O], Awaitable[object]]


class Interactive[O: BaseModel](Step):
    """
    A conversation between a person and an agent on `.fact/prompts/<prompt>.md`, until the person finishes it.

    Each turn resumes the same session, so its harness (`harness`, else the workflow's) must declare `resume`.
    """

    needs_workspace = True
    needs_resume = True  # every turn after the first resumes the session (`fact.sdk.check`)

    def __init__(
        self,
        label: str,
        *,
        prompt: str | None = None,
        output: type[O] | None = None,
        writes: bool = True,
        harness: Harness | None = None,
    ) -> None:
        super().__init__(label, StepExecutor.AGENT)
        self._prompt = prompt
        self.output = output
        self.writes = writes  # each turn ends with a checkpoint, as an `Agent` session does
        self.harness = harness  # its turns' harness (`fact.sdk.harness`); None: the workflow's

    @property
    def prompt(self) -> str:
        return self._prompt or self.id

    async def run_on(
        self, run: Run, context: str = "", *, apply: Apply[O] | None = None, commit: Commit[O] | None = None
    ) -> O | None:
        """Converse until Finish (or `commit`, a planning session's); return the last output. Apply runs `apply`."""
        return await run.interactive.converse(self, context, apply, commit)


@dataclass
class Session:
    """The state of the interactive step the run is in."""

    step: Interactive[Any]
    apply: Apply[Any] | None
    commit: Commit[Any] | None = None
    state: SessionState = SessionState.THINKING
    turns: int = 0
    reply: str = ""
    output: BaseModel | None = None
    session_id: str | None = None
    applied: dict[str, Any] | None = None  # what the last Apply wrote, when its result is a model
    notes: list[str] = field(default_factory=list)  # for the agent, with the next message: Applies, bad outputs
    plan_complete: bool = False  # the agent's last answer said its plan is complete; a person's message clears it
    commit_error: str | None = None  # why the last commit failed, until the next action

    def status(self, task_key: str) -> SessionStatus:
        return SessionStatus(
            stage_id=self.step.id,
            state=self.state,
            turns=self.turns,
            reply=self.reply,
            output=None if self.output is None else self.output.model_dump(mode="json"),
            session_id=self.session_id,
            can_apply=self.apply is not None and self.output is not None,
            applied=self.applied,
            plan_complete=self.plan_complete,
            can_commit=self.commit is not None
            and commit_refusal(self.output, plan_complete=self.plan_complete, task_key=task_key) is None,
            commit_error=self.commit_error,
        )


def action_refusal(session: Session, action: SessionAction, task_key: str) -> str | None:  # noqa: PLR0911
    """Say why the step cannot take `action` now; None when it can. `task_key`: the run's task, a commit's subject."""
    if session.state != SessionState.WAITING:
        return f"the step is {session.state}: wait for it to finish"
    match action.action:
        case SessionActionType.SEND if not action.text.strip():
            return "the message is blank"
        case SessionActionType.EDIT:
            return edit_refusal(session.step.output, session.step.id, action.output)
        case SessionActionType.COMMIT if session.commit is None:
            return f"{session.step.id} has nothing to commit"
        case SessionActionType.COMMIT:
            return commit_refusal(session.output, plan_complete=session.plan_complete, task_key=task_key)
        case SessionActionType.APPLY | SessionActionType.FINISH if session.commit is not None:
            return "a planning session ends with Commit plan: it takes no Apply or Finish"
        case SessionActionType.APPLY if session.apply is None:
            return f"{session.step.id} has nothing to apply"
        case SessionActionType.APPLY if session.output is None:
            return "there is no output to apply yet"
    return None
