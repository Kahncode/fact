"""
A `ChangeSet`'s `redescribe` step: a read-only session that describes the change again, from its final diff.

The PR opens with what the sessions before it answered, which review and CI fixes then make wrong. Once CI is green,
before classify, this session reads the diff and the task and answers the title, the summary, the assumptions that
still hold and a verdict per acceptance criterion (`ChangeDescription`), which replace the run's (`keep`).
`fact.sdk.change_set_flow` decides when it runs, updates the open PRs, and holds a change with an unmet criterion for a
person. It is apart from classify, which judges and may run on a model that writes no prose.
"""

from collections.abc import Sequence
from typing import TYPE_CHECKING, Annotated, Any

from pydantic import BaseModel, ConfigDict, StringConstraints
from temporalio import workflow
from temporalio.exceptions import ActivityError

with workflow.unsafe.imports_passed_through():
    from fact.core.activity_inputs import CriterionResult
    from fact.core.harness_spec import Harness
    from fact.core.payload_text import cut_text
    from fact.core.types import StepResult
    from fact.sdk.failures import CONTEXT_MAX_BYTES
    from fact.sdk.read_only import read_only_session
    from fact.sdk.review import Review
    from fact.sdk.run_machine import HarnessChooser
    from fact.sdk.steps import Agent

if TYPE_CHECKING:
    from fact.sdk.run import Run

REDESCRIBE_STAGE = "describe_change"  # the stage of a `redescribe` agent declared inline, in the `ChangeSet`

TITLE_MAX_CHARS = 256  # GitHub refuses a longer PR title
Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class ChangeDescription(BaseModel):
    """What a `ChangeSet`'s `redescribe` session answers about the final change; it replaces what the PR said."""

    model_config = ConfigDict(frozen=True)

    title: Annotated[Text, StringConstraints(max_length=TITLE_MAX_CHARS)]
    summary: Text
    assumptions: list[str]  # those that still hold
    criteria: list[CriterionResult]  # every acceptance criterion, judged on the final diff


def checked_redescribe(agent: Agent[Any] | None) -> Agent[Any] | None:
    """Return `agent`, refused when its answer could not be read, or when it may write or ask a person."""
    if agent is None:
        return None
    if not isinstance(agent, Agent) or agent.answer is not ChangeDescription:
        msg = "`redescribe` is an `Agent` with `answer=ChangeDescription`"
        raise TypeError(msg)
    if agent.writes or agent.ask:
        msg = "`redescribe` only reads the change and asks no one: give the `Agent` `writes=False` and `ask=False`"
        raise TypeError(msg)
    return agent


def _described(run: Run) -> str:
    """Build the session's `$context`: what the PR says, which earlier sessions wrote."""
    title, summary = run.pull_requests.pr_text()
    assumptions = "\n".join(f"- {a}" for a in run.assumptions)
    criteria = "\n".join(
        f"- {'met' if c.met else 'NOT met'}: {c.text}" + (f"\n  Evidence: {c.evidence}" if c.evidence else "")
        for c in run.criteria
    )
    parts = [
        f"## Title\n\n{title}",
        f"## Summary\n\n{summary}",
        f"## Assumptions\n\n{assumptions or 'None.'}",
        f"## Acceptance criteria as last judged\n\n{criteria or 'Not judged.'}",
    ]
    return cut_text("\n\n".join(parts), CONTEXT_MAX_BYTES)


async def describe_again(
    run: Run, agent: Agent[Any], harness: Harness | HarnessChooser | None = None
) -> tuple[ChangeDescription | str, StepResult | None]:
    """
    Run the session; return its answer, or why there is none usable, and its step (None when its activity failed).

    `harness` is the `ChangeSet` call's.
    """
    prompt = run.stage(agent.id).prompt or agent.prompt
    assumptions = list(run.assumptions)
    try:
        step = await read_only_session(run, agent.id, prompt, _described(run), harness or agent.harness)
    except ActivityError as exc:  # timed out, interrupted twice, or the step could not start
        return f"the PR may not describe the final change, the session failed: {exc.cause or exc}", None
    result = agent.parse(step)
    if result.answer is None:
        run.assumptions = assumptions  # a session refused after it passed had added its own
        why = f"the PR may not describe the final change, the session ended {result.outcome}: {result.summary}"
        return why, step
    return result.answer, step


def keep(run: Run, answer: ChangeDescription, review: Review | None) -> Review:
    """Make `answer` what the run's PRs say; return `review` with its verdicts, for classify."""
    run.pr_title, run.pr_summary = answer.title, answer.summary
    run.assumptions = [a.strip() for a in answer.assumptions if a.strip()]
    run.criteria = list(answer.criteria)
    return (review or Review()).model_copy(update={"criteria": list(answer.criteria)})


def unmet_reasons(criteria: Sequence[CriterionResult]) -> list[str]:
    """Say, for a person's review, which acceptance criteria the final change does not meet, and why."""
    return [
        f"an acceptance criterion is not met: {c.text}" + (f" ({c.evidence})" if c.evidence.strip() else "")
        for c in criteria
        if not c.met
    ]
