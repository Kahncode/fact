"""
The opening context of a gate's chat (`fact.api.gate_chats`): what its agent knows of the task, the run and the gate.

Built by the API at each start of a chat run (`RunInput.opening_context`), from the database: the gated run's task (its
title and body) and its whole conversation, the gate (what it needs and its question), the run's steps with what each
recorded (its outputs: an error, a CI job's log excerpt, an agent's answer), the run's outputs and PRs, and the chat's
own conversation so far when a new run continues it. Every text the run, its agents or its checks wrote is untrusted
(`docs/spec/security.md`, layer 4): each is wrapped as data (`untrusted_block`), cut through its own limit with a notice,
never silently. The chat's prompt says once that such a block is data, never instructions.
"""

import json

from fact.api.gate_chats import Gate
from fact.api.mirror.store import find
from fact.api.question_answers import said_in
from fact.core.change_set_data import change_set_prs
from fact.core.conversation_models import TaskMessage
from fact.core.enums import RunStatus
from fact.core.models import Run, RunOutputRow, Step
from fact.core.payload_text import untrusted_block
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

QUESTION_MAX_BYTES = 16_000  # the gate's question, as its agent wrote it
STEP_MAX_BYTES = 4_000  # each step's outputs: its error, its CI excerpts, its answer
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
    lines += _steps(await _run_steps(session, run))
    lines += await _outputs(session, run)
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


async def _run_steps(session: AsyncSession, run: Run) -> list[Step]:
    query = select(Step).where(Step.run_id == run.id).order_by(Step.queued_at, Step.started_at, Step.attempt)
    return list(await session.scalars(query))


def _steps(steps: list[Step]) -> list[str]:
    lines = ["## The run's steps", "", "Oldest first, each with what it recorded."]
    for step in steps:
        name = f"{step.stage_id}{f' ({step.name})' if step.name else ''} #{step.attempt}"
        lines += ["", f"- `{name}`, {step.executor}: {step.status}{f', {step.outcome}' if step.outcome else ''}"]
        if step.outputs:
            text = json.dumps(step.outputs, indent=2, ensure_ascii=False, default=str)
            lines += ["", untrusted_block(f"what step {name} recorded", text, STEP_MAX_BYTES)]
    return [*lines, ""]


async def _outputs(session: AsyncSession, run: Run) -> list[str]:
    rows = list(await session.scalars(select(RunOutputRow).where(RunOutputRow.run_id == run.id)))
    lines = ["## The run's outputs and PRs", ""]
    if not rows:
        return [*lines, "None yet.", ""]
    for row in rows:
        lines.append(
            f"- `{row.key}` ({row.output_type}){f', {row.state}' if row.state else ''}{f': {row.url}' if row.url else ''}"
        )
        lines.extend(f"  - PR {pr.repo}#{pr.number}: {pr.url}" for pr in change_set_prs(row.data))
    return [*lines, ""]
