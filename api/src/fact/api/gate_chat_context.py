"""
The opening context of a gate's chat (`fact.api.gate_chats`): what its agent knows of the task, the run and the gate.

Built by the API at each start of a chat run (`RunInput.opening_context`), from the database: the gated run's task (its
title and body) and its whole conversation, the gate (what it needs and its question), the run's steps with what each
recorded (its outputs: an error, a CI job's log excerpt, an agent's answer), the run's outputs and PRs, and the chat's
own conversation so far when a new run continues it. Every text the run, its agents or its checks wrote is untrusted
(`docs/spec/security.md`, layer 4): each is wrapped as data (`untrusted_block`), cut through its own limit with a notice,
never silently. The chat's prompt says once that such a block is data, never instructions.
"""

from fact.api.gate_chats import Gate
from fact.api.mirror.store import find
from fact.api.question_answers import said_in
from fact.api.run_context import outputs_section, run_steps, steps_section
from fact.core.conversation_models import TaskMessage
from fact.core.enums import RunStatus
from fact.core.models import Run
from fact.core.payload_text import untrusted_block
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

QUESTION_MAX_BYTES = 16_000  # the gate's question, as its agent wrote it
OPENING = (
    "A person opened this chat on gate `{gate_id}` of run `{run_id}` (workflow `{workflow}`), which waits at that"
    " gate for their answer. Everything fact knows of the task, the run and the gate follows."
)
FAILED = (
    "The run failed while it waited: the answer now goes to the task's next run, which may start once it is given. There"
    " is no run left to stop, so propose `reject` only on a choice."
)


async def gate_context(session: AsyncSession, gate: Gate, chat_key: str, review: str = "") -> str:
    """
    Return the chat's opening context (module docstring), in markdown.

    `review`: its conversation and the reviews of its open `.fact/` PR (`fact.api.chat_reviews`), when it has one.
    """
    run = gate.run
    lines = [OPENING.format(gate_id=gate.gate_id, run_id=run.id, workflow=run.workflow_type), ""]
    if run.status == RunStatus.FINISHED:
        lines += [FAILED, ""]
    lines += await _task(session, run)
    lines += _conversation("The task's conversation", await _messages(session, run.task_key))
    lines += _gate(gate)
    lines += steps_section(await run_steps(session, run))
    lines += await outputs_section(session, run)
    if review:
        lines += ["## This chat's PR", "", review]
    elif earlier := await _messages(session, chat_key):
        lines += _conversation("This chat so far (an earlier session of it)", earlier)
    return "\n".join(lines).rstrip() + "\n"


async def _task(session: AsyncSession, run: Run) -> list[str]:
    row = await find(session, run.task_key)
    title = row.title if row is not None and row.title else run.task_key
    body = (row.body or "").strip() if row is not None else ""
    return ["## The task", "", f"`{run.task_key}`: {title}", "", body or "(no description)", ""]


async def _messages(session: AsyncSession, task_key: str) -> list[TaskMessage]:
    query = (
        select(TaskMessage)
        .where(func.lower(TaskMessage.task_key) == task_key.lower())
        .order_by(TaskMessage.at, TaskMessage.id)
    )
    return list(await session.scalars(query))


def _conversation(heading: str, messages: list[TaskMessage]) -> list[str]:
    lines = [f"## {heading}", ""]
    if not messages:
        return [*lines, "None yet.", ""]
    for each in messages:
        lines += [f"**{each.author_type}** ({each.author}, {each.source}): {said_in(each)}", ""]
    return lines


def _gate(gate: Gate) -> list[str]:
    need = gate.details.human_need or "a choice: approve or decline"
    lines = ["## The gate", "", f"Gate `{gate.gate_id}`, at stage `{gate.step.stage_id}`. It needs: {need}."]
    if not gate.details.human_need:
        approve, decline = gate.details.approve_label or "Approve", gate.details.decline_label or "Decline"
        lines.append(f"Its two buttons: `{approve}` (`approve`) and `{decline}` (`reject`).")
    question = gate.question.strip() or "(it says nothing more)"
    return [
        *lines,
        "",
        "What it asks, as the run wrote it:",
        "",
        untrusted_block("the gate's question", question, QUESTION_MAX_BYTES),
        "",
    ]
