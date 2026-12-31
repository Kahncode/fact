"""The `Interactive` step type (run by `fact.sdk.interactive`), the state of the one a run is in, and its refusals."""

from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from pydantic import BaseModel
from temporalio import workflow

with workflow.unsafe.imports_passed_through():
    from fact.core.chat_questions import ChatQuestion
    from fact.core.enums import StepExecutor
    from fact.core.gates import (
        ALREADY_CHANGES,
        QueuedMessage,
        SessionAction,
        SessionActionType,
        SessionPhase,
        SessionState,
        SessionStatus,
    )
    from fact.core.harness_spec import Harness
    from fact.core.types import RunInput
    from fact.sdk.attached_files import AttachedFiles
    from fact.sdk.interactive_choices import checked_choices, pick_refusal
    from fact.sdk.interactive_early import EarlyMessages
    from fact.sdk.interactive_fact import chat_refusal, missing_texts
    from fact.sdk.interactive_turns import commit_refusal, edit_refusal
    from fact.sdk.script import Script
    from fact.sdk.steps import Step

if TYPE_CHECKING:
    from fact.sdk.run import Run
    from fact.sdk.run_machine import HarnessChooser

type Apply[O: BaseModel] = Callable[[O], Awaitable[object]]
type Commit[O: BaseModel] = Callable[[O], Awaitable[object]]


class Interactive[O: BaseModel](Step):
    """
    A conversation between a person and an agent on `.fact/prompts/<prompt>.md`, until the person finishes it.

    Each turn resumes the same session, so its harness (`harness`, else the workflow's) must declare `resume`. It may be
    `first_usable([...])`, each of which must: the chat stays on the one it started on while its machine can use it.

    `paths` limits what its turns may change, as `Agent(paths=...)` does: a turn that changed another path has its
    clones restored to their heads at the turn's start and pushes nothing, and the person and the agent are told.
    `chat_paths` limits them to what a chat may change instead: the project's planning paths, and `.fact/**` of its home,
    which its commit opens as a PR of its own (`fact.sdk.interactive_fact`).
    `check`, a `Script` the workflow declares as a stage too, runs after each turn (its checkpoint done): whether it
    passed is on the session's status, and a commit is refused until the last one passed (instead of the agent saying
    its plan is complete). With `chat_paths` it runs after a turn that changed `.fact/` alone, and a commit needs both.
    `commit_label` names the commit to the person (`Commit plan`, an editing session's `Open PR`).

    `discusses_first`: the chat starts as a discussion, whose turns may change no file at all (one that did is undone and
    pushes nothing), with no check and no commit, and may end as one. The person's `change` (an ending of the chat's,
    `fact.core.gates.SessionActionType.CHANGE`) makes `paths`, `check` and the commit hold from its own turn on.

    `choices` offers the person several harnesses by name, the first the default, instead of one `harness`
    (`fact.sdk.interactive_choices`): each must declare `resume`.
    """

    needs_workspace = True
    needs_resume = True  # every turn after the first resumes the session (`fact.sdk.check`)

    def __init__(  # noqa: PLR0913 - the step's options, each a keyword
        self,
        label: str,
        *,
        prompt: str | None = None,
        output: type[O] | None = None,
        writes: bool = True,
        harness: Harness | HarnessChooser | None = None,
        paths: Sequence[str] | None = None,
        chat_paths: bool = False,
        check: Script[Any, Any] | None = None,
        commit_label: str = "Commit plan",
        choices: Mapping[str, Harness] | None = None,
        discusses_first: bool = False,
        description: str | None = None,
        folded: bool = False,
        hidden_until_started: bool = False,
    ) -> None:
        super().__init__(
            label,
            StepExecutor.AGENT,
            description=description,
            folded=folded,
            hidden_until_started=hidden_until_started,
        )
        self.choices = checked_choices(label, choices, harness)  # by name, the default first; empty: none
        if paths is not None and (isinstance(paths, str) or not all(isinstance(p, str) and p.strip() for p in paths)):
            msg = f"Interactive {label!r}: `paths` is a list of glob patterns, such as ['.fact/**']"
            raise TypeError(msg)
        if paths and not writes:
            msg = f"Interactive {label!r}: `paths` limits what a step writes; a `writes=False` step checkpoints nothing"
            raise TypeError(msg)
        if chat_paths and (paths or not writes):
            msg = f"Interactive {label!r}: `chat_paths` is a writing step's whole limit, given without `paths`"
            raise TypeError(msg)
        if check is not None and not isinstance(check, Script):
            msg = f"Interactive {label!r}: `check` is a `Script` the workflow declares, such as fact-check"
            raise TypeError(msg)
        self._prompt = prompt
        self.output = output
        self.writes = writes  # each turn ends with a checkpoint, as an `Agent` session does
        # its turns' harness (`fact.sdk.harness`), the default choice with `choices`; None: the workflow's
        self.harness = next(iter(self.choices.values())) if self.choices else harness
        self.paths = tuple(paths or ())  # the only paths its turns may change; empty: any
        self.chat_paths = chat_paths  # they may change the planning paths and the home's `.fact/`
        self.check = check  # run after each turn; a commit waits for it to pass
        self.commit_label = commit_label
        self.discusses_first = discusses_first  # no turn changes a file before the person's `change`

    @property
    def prompt(self) -> str:
        return self._prompt or self.id

    async def run_on(
        self, run: Run, context: str = "", *, apply: Apply[O] | None = None, commit: Commit[O] | None = None
    ) -> O | None:
        """Converse until Finish (or `commit`, a planning session's); return the last output. Apply runs `apply`."""
        return await run.interactive.converse(self, context, apply, commit)


@dataclass
class Session[O: BaseModel]:
    """The state of the interactive step the run is in."""

    step: Interactive[O]
    apply: Apply[O] | None
    commit: Commit[O] | None = None
    state: SessionState = SessionState.THINKING
    turns: int = 0
    reply: str = ""
    output: O | None = None
    session_id: str | None = None
    applied: dict[str, Any] | None = None  # what the last Apply wrote, when its result is a model
    notes: list[str] = field(default_factory=list)  # for the agent, with the next message: Applies, bad outputs
    plan_complete: bool = False  # the agent's last answer said its plan is complete; a person's message clears it
    complete_before: bool = False  # `plan_complete` before the last message cleared it: a command turn puts it back
    questions: list[ChatQuestion] = field(default_factory=list)  # asked and open: a person's message closes them
    questions_before: list[ChatQuestion] = field(default_factory=list)  # as `complete_before`, the open questions
    # the step's context, given as the session's instructions on every turn (a harness declaring `instructions`,
    # `fact.sdk.interactive_prompts`); None: each turn's prompt holds what the agent needs
    instructions: str | None = None
    context: str = ""  # the step's context, as the opening turn got it, for a session that starts anew
    # the opening turn's whole prompt on a harness taking no instructions (`fact.sdk.interactive_harness`); None after it
    opening: str | None = None
    commit_error: str | None = None  # why the last commit failed, until the next action
    check_passed: bool | None = None  # the last check after a turn passed (`Interactive.check`); None: not run yet
    check_summary: str | None = None
    phase: SessionPhase | None = None  # where the running turn is (`state` thinking)
    queued: QueuedMessage | None = None  # the message sent while a turn ran: the next turn's, once this one ends
    # the messages sent before the agent's first reply, which join its first turn; None once it replied, or for a
    # restored draft, whose agent already did
    early: EarlyMessages | None = None
    attached: AttachedFiles = field(default_factory=AttachedFiles)  # the files of the chat's messages
    choice: str | None = None  # the step's choice its turns run on (`Interactive.choices`); None: it offers none
    # a planning session's work branch changes files against the default branch, as its last checkpoint read: its
    # proposal then needs a commit subject (`fact.sdk.interactive_turns.missing_commit_title`)
    spec_changed: bool = False
    title_asked: bool = False  # the planner was asked for its commit subject since the person's last message
    # a chat's `.fact/` change (`fact.sdk.interactive_fact`): the one it holds ("" none), and the one last checked
    fact_tree: str = ""
    checked_tree: str = ""
    saving: bool = False  # the last turn's checkpoint and check run, in the background (`fact.sdk.interactive_saves`)
    fixes: int = 0  # the agent's own turns on a failed check since the person's last message
    discussing: bool = False  # its turns may change nothing yet (`Interactive.discusses_first`), until a `change`
    fix_due: bool = False  # the last check failed and the agent fixes it next, unless the person writes first

    @property
    def title_due(self) -> bool:
        """Whether the planner is asked next, without the person, for a text its plan lacks (once per message)."""
        return self.plan_complete and not self.questions and not self.title_asked and bool(missing_texts(self))

    @property
    def harness(self) -> Harness | HarnessChooser | None:
        """The harness its turns declare: the picked choice's, else the step's own (None: the workflow's)."""
        return self.step.choices.get(self.choice or "", self.step.harness)

    def take_queued(self) -> SessionAction | None:
        """Return the message queued behind the last turn, to send now; None without one."""
        queued, self.queued = self.queued, None
        if queued is None:
            return None
        said = {name: getattr(queued, name) for name in ("text", "author", "choice", "answers", "files")}
        return SessionAction(action=SessionActionType.SEND, **said)

    def refusal(self, run: RunInput) -> str | None:
        """Say why the commit cannot run now; None when it can. `run`: the run's input, whose task the plan is about."""
        if self.questions:
            return "the agent asked a question: answer it first"
        if self.discussing:
            return "nothing is changed yet: this chat is still a discussion"
        if self.step.chat_paths:
            return chat_refusal(self, run)
        check = self.step.check
        return commit_refusal(
            self.output,
            plan_complete=self.plan_complete,
            task_key=run.plan_task or run.task.key,
            check=None if check is None else (check.label, self.check_passed, self.check_summary or ""),
            spec_changed=self.spec_changed,
            gate=run.plan_task is not None,
        )

    def status(self, run: RunInput) -> SessionStatus:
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
            can_commit=self.commit is not None and not self.saving and self.refusal(run) is None,
            commit_error=self.commit_error,
            check_passed=self.check_passed,
            check_summary=self.check_summary,
            phase=self.phase if self.state == SessionState.THINKING else None,
            queued=self.queued,
            joins_turn=self.early is not None,
            choice=self.choice,
            saving=self.saving,
            questions=self.questions,
            discussing=self.discussing,
        )


def action_refusal(session: Session, action: SessionAction, run: RunInput) -> str | None:
    """
    Say why the step cannot take `action` now; None when it can. `run`: the run's input (its task, a commit's subject).

    A message while a turn runs is taken (queued, `Session.queued`, or joining the first turn, `Session.early`); Cancel only while one is queued. While the last
    turn's save runs, a message and an edit are taken, Commit, Pause, Apply and Finish refused. A message's pick
    (`SessionAction.choice`) is checked against the chat's current choice (`fact.sdk.interactive_choices`).
    """
    if action.action == SessionActionType.SEND and not action.text.strip() and not action.files:
        return "the message is blank"
    picked = action.choice if action.action == SessionActionType.SEND else None
    if picked is not None and (problem := pick_refusal(session.step, picked, session.choice, run)) is not None:
        return problem
    if action.action == SessionActionType.CANCEL:
        return None if session.queued is not None else "no message is queued"
    if action.action == SessionActionType.SEND and session.state == SessionState.THINKING:
        return None  # queued behind the turn
    if session.state != SessionState.WAITING:
        return f"the step is {session.state}: wait for it to finish"
    return _waiting_refusal(session, action, run)


# what waits for the last turn's save (`fact.sdk.interactive_saves`): a message, an edit and Cancel do not
_AFTER_SAVE = {SessionActionType.COMMIT, SessionActionType.PAUSE, SessionActionType.APPLY, SessionActionType.FINISH}


def _saving_refusal(session: Session, action: SessionActionType) -> str:
    """Say that `action` waits for the last turn's checkpoint (and check) to end."""
    what = session.step.commit_label if action == SessionActionType.COMMIT else str(action).capitalize()
    checked = " and checked" if session.step.check is not None and not session.step.chat_paths else ""
    return f"the last turn's changes are being saved{checked}: {what} waits until then"


def _waiting_refusal(session: Session, action: SessionAction, run: RunInput) -> str | None:  # noqa: PLR0911
    """Say why the step, waiting for the person, cannot take `action`; None when it can."""
    if session.saving and action.action in _AFTER_SAVE:
        return _saving_refusal(session, action.action)
    match action.action:
        case SessionActionType.EDIT:
            return edit_refusal(session.step.output, session.step.id, action.output)
        case SessionActionType.CHANGE if not session.discussing:
            return ALREADY_CHANGES
        case SessionActionType.CHANGE if not action.text.strip():
            return "the change says nothing to do"
        case SessionActionType.COMMIT if session.commit is None:
            return f"{session.step.id} has nothing to commit"
        case SessionActionType.COMMIT:
            return session.refusal(run)
        case SessionActionType.APPLY | SessionActionType.FINISH if session.commit is not None:
            return f"a planning session ends with {session.step.commit_label}: it takes no Apply or Finish"
        case SessionActionType.APPLY if session.apply is None:
            return f"{session.step.id} has nothing to apply"
        case SessionActionType.APPLY if session.output is None:
            return "there is no output to apply yet"
    return None
