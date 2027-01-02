"""The interactive step's helpers: a turn's schema, an Apply's text, the `proposal` output and its resumption, refusals."""

import json
from datetime import timedelta
from typing import Annotated, Any

from fact.core.chat_questions import QUESTIONS_MAX, ChatQuestion
from fact.core.enums import OutputType
from fact.core.proposal import Proposal
from fact.core.proposal_writes import ApplyResult
from fact.core.run_output_keys import PROPOSAL_KEY
from fact.core.subject_refusal import subject_refusal
from fact.core.types import RunOutput
from pydantic import BaseModel, Field, TypeAdapter, ValidationError

OUTPUT_DESCRIPTION = "The current structured output, whole, when you have one; leave it out to keep the last one."
REPLY_DESCRIPTION = (
    "Your whole reply to the person this turn, in markdown: everything they must read but your questions. "
    "Nothing written outside this field reaches them."
)
QUESTIONS_DESCRIPTION = (
    "What you ask the person this turn, in order: the page shows each with its options to click. Never write a "
    "question in the reply. Leave it out when you ask nothing."
)
# at most what one message answers: the person could send no answer to a longer list
_QUESTIONS = TypeAdapter(Annotated[list[ChatQuestion], Field(max_length=QUESTIONS_MAX)])


def turn_schema(output: type[BaseModel] | None) -> dict[str, Any]:
    """
    Return what a turn's answer adds to the prompt's schema: the required `reply`, its `questions`, then `output` (the step's model).

    The reply is a field of the answer, not the agent's text before it: a model may return that text as a summarized
    progress update (a `thinking` block), and a tool's input is never summarized. It comes first, so it is written, and
    streamed (`fact.harness.claude_code.reply_stream`), before the output.
    """
    properties: dict[str, Any] = {"reply": {"type": "string", "description": REPLY_DESCRIPTION}}
    asked = _QUESTIONS.json_schema()
    defs = asked.pop("$defs")
    properties["questions"] = {**asked, "description": QUESTIONS_DESCRIPTION}
    extra: dict[str, Any] = {"properties": properties, "required": ["reply"], "$defs": defs}
    if output is not None:
        schema = output.model_json_schema()
        defs.update(schema.pop("$defs", {}))
        properties["output"] = {**schema, "description": OUTPUT_DESCRIPTION}
    return extra


def turn_questions(outputs: dict[str, Any]) -> tuple[list[ChatQuestion], str | None]:
    """Return what a turn's answer asks, and why its `questions` are refused (none is then asked); None when not."""
    try:
        return _QUESTIONS.validate_python(outputs.get("questions") or []), None
    except ValidationError as exc:
        return [], f"Your last questions are not valid, so the person was not shown them. Ask them again: {exc}"


NO_REPLY = "(No reply this turn: the agent gave only its structured answer.)"


def turn_reply(final_message: str, outputs: dict[str, Any]) -> str:
    """
    Return a turn's reply: its answer's `reply`, else the agent's final text, else its `question`, else `NO_REPLY`.

    The final text stands in for an answer without a `reply` (a session that started before the field), unless that
    text is the structured answer itself: a harness whose answer is the agent's last message (Codex's
    `--output-schema`) gives the answer as its final message when the agent wrote no text before it.
    """
    reply = outputs.get("reply")
    if isinstance(reply, str) and reply.strip():
        return reply
    try:
        parsed = json.loads(final_message)
    except ValueError:
        parsed = None
    if final_message.strip() and not isinstance(parsed, dict):
        return final_message
    return str(outputs.get("question") or NO_REPLY)


def applied_text(result: object) -> str:
    """Say what an Apply did, for the conversation: its text, its model as JSON, or that it is done."""
    if result is None:
        return "Applied."
    if isinstance(result, BaseModel):
        return result.model_dump_json(indent=2)
    return str(result)


def applied_problem(result: object) -> str | None:
    """Say what an Apply did not write, for the conversation: a proposal's dropped labels; None when nothing."""
    return result.dropped_text() if isinstance(result, ApplyResult) else None


def proposal_output(output: BaseModel) -> RunOutput:
    """Return a planning session's current proposal as the run's `proposal` output."""
    return RunOutput(output_type=OutputType.PROPOSAL, key=PROPOSAL_KEY, data=output.model_dump(mode="json"))


EDITED = "## The person edited your output"


def edited_note(output: BaseModel) -> str:
    """Tell the agent, with the next message, of the person's edit of its output: the current one now."""
    edited = output.model_dump_json(indent=2, exclude_defaults=True)
    return f"{EDITED}\n\nThis is the current one now; build on it.\n\n```json\n{edited}\n```"


FIX = (
    "fact checked your changes after your last turn, and the check did not pass (above). Fix what it names. Your reply "
    "goes to the person, who did not write to you and never reads the check: say in a few plain lines what was wrong "
    "and what you changed, without naming the check's command."
)
LAST_FIX = (
    "The check still does not pass after your fix (above). This is the last turn fact starts on it before the person "
    "writes again: fix what it names. Your reply goes to the person, who never reads the check: say in plain words, "
    "without naming the check's command, what is wrong, what you changed, and, unless you are sure it now passes, "
    "what you need from them."
)


def fix_message(*, last: bool) -> str:
    """Return the prompt of the agent's own turn on a failed check (`fact.sdk.interactive_saves`); `last`: its last."""
    return LAST_FIX if last else FIX


RESUMED = "## Your proposal from the last session"
RESUMED_SESSION = (
    "The person resumed this planning session: its run had stopped, and your session is restored as it was. Pick up "
    "where you left off: say briefly where the plan stands and what you need from them next."
)


MESSAGE = "## The person's message"


def with_message(context: str, text: str) -> str:
    """Return a new session's opening context followed by the message the person resumed its draft with."""
    return f"{context}\n\n{MESSAGE}\n\n{text}".strip()


def stopped_text(*, idle: bool, after: timedelta) -> str:
    """Say, in the conversation, that a planning run stopped and kept its draft."""
    why = f"No message for {_duration(after)}, so this planning run stopped." if idle else "Paused."
    return f"{why} The draft is saved: a message picks it up where it stopped, and Discard draft deletes it."


def _duration(span: timedelta) -> str:
    minutes = int(span.total_seconds() // 60)
    if minutes and minutes % 60 == 0:
        hours = minutes // 60
        return f"{hours} hour{'' if hours == 1 else 's'}"
    if minutes:
        return f"{minutes} minute{'' if minutes == 1 else 's'}"
    return f"{int(span.total_seconds())} seconds"


def resumed_proposal(
    stored: dict[str, Any] | None, model: type[BaseModel] | None, context: str
) -> tuple[BaseModel | None, str]:
    """
    Return a continued session's stored proposal as its current output, and the opening context that shows it.

    A proposal that no longer matches the step's model is left out, and the context says so.
    """
    if stored is None or model is None:
        return None, context
    try:
        output = model.model_validate(stored)
    except ValidationError as exc:
        return (
            None,
            f"{context}\n\n{RESUMED}\n\nIt no longer matches {model.__name__}, so it is left out: {exc}".strip(),
        )
    shown = output.model_dump_json(indent=2, exclude_defaults=True)
    note = (
        f"{RESUMED}\n\nThis session continues one that ended uncommitted; this was its last proposal and is the current "
        f"one now. Build on it.\n\n```json\n{shown}\n```"
    )
    return output, f"{context}\n\n{note}".strip()


def commit_refusal(  # noqa: PLR0911, PLR0913 - one refusal per reason, the facts they need
    output: BaseModel | None,
    *,
    plan_complete: bool,
    task_key: str,
    check: tuple[str, bool | None, str] | None = None,
    spec_changed: bool = False,
    gate: bool = False,
    closed: bool = False,
) -> str | None:
    """
    Say why the commit cannot run now: no output, a plan its agent did not call complete, a subject left an idea.

    A proposal whose session changed the spec (`spec_changed`) and that has no commit subject is not complete either
    (`missing_commit_title`): the planner is asked for it on its own (`fact.sdk.interactive`).

    With `check` (its label, whether its last run passed, what it said: `Interactive.check`), the check passing
    replaces the agent's word that the plan is complete. `gate`: a gate's chat's, `task_key` the gated run's task;
    `closed`: the task was closed as the session started, and stays as it is.
    """
    if check is not None:
        label, passed, summary = check
        if (problem := check_refusal(label, summary, passed=passed)) is not None:
            return problem
        return "the agent has written no output to commit yet" if output is None else None
    if output is None:
        return NO_PROPOSAL
    if not plan_complete:
        return INCOMPLETE
    if missing_commit_title(output, spec_changed=spec_changed):
        return NO_COMMIT_TITLE
    if isinstance(output, Proposal):
        return subject_refusal(output, task_key, gate=gate, closed=closed)
    return None


def check_refusal(label: str, summary: str, *, passed: bool | None) -> str | None:
    """Say why the check `label` holds the commit: its last run did not pass, or it has not run; None when it passed."""
    if passed is None:
        return f"{label} has not run yet: it runs after the agent's next turn"
    return None if passed else f"the last {label} did not pass: {summary}".strip().removesuffix(":")


NO_PROPOSAL = "there is no proposal to commit yet"
INCOMPLETE = "the planner has not said the plan is complete: ask it to finish the plan first"
NO_COMMIT_TITLE = "the proposal changes the spec but has no commit subject (commit_title): the planner is asked for it"
ASK_COMMIT_TITLE = (
    "Your plan changes the spec, but your proposal has no `commit_title`, so it cannot be committed. Answer again with "
    "the whole proposal and its `commit_title`: one line, a conventional commit subject saying what was decided (never "
    "only a task key), and `decisions`, one line each, if they are missing. Change nothing else."
)


def missing_commit_title(output: BaseModel | None, *, spec_changed: bool) -> bool:
    """Whether `output` is a proposal with spec changes (`spec_changed`) and no commit subject: not complete."""
    return spec_changed and isinstance(output, Proposal) and not output.commit_title


def edit_refusal(model: type[BaseModel] | None, step_id: str, output: dict[str, Any] | None) -> str | None:
    """Say why an edit cannot replace the step's output: no output model, none given, or one that does not match."""
    if model is None:
        return f"{step_id} has no output to edit"
    if output is None:
        return "the edit holds no output"
    try:
        model.model_validate(output)
    except ValidationError as exc:
        return f"the edited output does not match {model.__name__}: {exc}"
    return None
