"""
What a chat's agent is told of a run, in markdown: its steps, each with what it recorded, and its outputs and PRs.

Shared by a gate's chat (`fact.api.gate_chat_context`) and a chat about a run or a step (`fact.api.chat_about_context`).
What a run, its agents or its checks wrote is untrusted (`docs/spec/security.md`, layer 4): each text is wrapped as data
(`untrusted_block`), cut through its own limit with a notice.
"""

import json

from fact.core.change_set_data import change_set_prs
from fact.core.models import Run, RunOutputRow, Step
from fact.core.payload_text import untrusted_block
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

STEP_MAX_BYTES = 4_000  # each step's outputs: its error, its CI excerpts, its answer


async def run_steps(session: AsyncSession, run: Run) -> list[Step]:
    """Return the run's steps, oldest first."""
    query = select(Step).where(Step.run_id == run.id).order_by(Step.queued_at, Step.started_at, Step.attempt)
    return list(await session.scalars(query))


def step_lines(step: Step, max_bytes: int = STEP_MAX_BYTES) -> list[str]:
    """Return one step: how it stands, then what it recorded."""
    name = f"{step.stage_id}{f' ({step.name})' if step.name else ''} #{step.attempt}"
    lines = ["", f"- `{name}`, {step.executor}: {step.status}{f', {step.outcome}' if step.outcome else ''}"]
    if step.outputs:
        text = json.dumps(step.outputs, indent=2, ensure_ascii=False, default=str)
        lines += ["", untrusted_block(f"what step {name} recorded", text, max_bytes)]
    return lines


def steps_section(steps: list[Step]) -> list[str]:
    """Return the run's steps as a section."""
    lines = ["## The run's steps", "", "Oldest first, each with what it recorded."]
    return [*lines, *(line for step in steps for line in step_lines(step)), ""]


async def outputs_section(session: AsyncSession, run: Run) -> list[str]:
    """Return what the run produced, its PRs with it, as a section."""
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
