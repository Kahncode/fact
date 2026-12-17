"""
The follow-ups' `dedupe` session, its pure half: brief it, parse its answer and sort the follow-ups by what it decided.

Safe in workflow code. Before the `follow_ups` step files anything (`fact.sdk.follow_ups`), a read-only session
(`.fact/prompts/dedupe_follow_ups.md`) gets the run's follow-ups, numbered, and the project's open tasks
(`read_open_tasks`, from the API's mirror), the task list as untrusted data, and answers per follow-up `new`,
`adds_to` an open idea (with the text to add) or `covered` by an open task (with why).

fact checks the answer before it writes anything: one decision per follow-up, each number once. An answer that does
not parse, misses a follow-up or names a key the list does not hold is not used: every follow-up is filed as new and
the reason is the step's warning, so none is lost. An `adds_to` naming a task that is not an open idea (a planned or
ready task, whose approved text fact never edits) is refused and that follow-up filed as new, the refusal part of
the warning too.

The run's human actions follow its follow-ups in the same numbering, under a heading of their own: the session answers
`new` or `covered` for each, never `adds_to` (a human action is filed as its own human task, never inside an idea). An
`adds_to` on one is refused, that action filed as new and the refusal part of the warning.
"""

from collections.abc import Sequence
from typing import Literal

from fact.core.enums import StepOutcome
from fact.core.follow_ups import CoveredFollowUp, FollowUp, FollowUpAppend, HumanAction, OpenTask, OpenTasks
from fact.core.payload_text import cut_text, untrusted_block
from fact.core.types import StepResult
from pydantic import BaseModel, ConfigDict, Field, ValidationError

DEDUPE_PROMPT = "dedupe_follow_ups"
OPEN_TASKS_MAX_BYTES = 64 * 1024  # the open tasks' block in the session's context
FOLLOW_UPS_MAX_BYTES = 64 * 1024  # the follow-ups' part of it
OPEN_TASKS_SOURCE = "the project's open tasks (fact's task mirror)"


class DedupeDecision(BaseModel):
    """What the session decided for item number `follow_up` (from 1): a follow-up, or a human action after them."""

    model_config = ConfigDict(frozen=True)

    follow_up: int
    decision: Literal["new", "adds_to", "covered"]
    key: str = ""  # the idea it adds to, or the task that covers it
    text: str = ""  # `adds_to`: the text to add to the idea
    why: str = ""  # `covered`: why that task covers it


class DedupeAnswer(BaseModel):
    """The session's structured answer (`.fact/prompts/dedupe_follow_ups.schema.json`)."""

    model_config = ConfigDict(frozen=True)

    decisions: list[DedupeDecision]


class DedupePlan(BaseModel):
    """
    What to write: the new follow-ups (one idea), the sections to append, those covered, and the warning.

    `new_actions` are the human actions to file (one human task each), `covered_actions` those an open task covers.
    """

    model_config = ConfigDict(frozen=True)

    new: list[FollowUp] = Field(default_factory=list)
    appends: list[FollowUpAppend] = Field(default_factory=list)
    covered: list[CoveredFollowUp] = Field(default_factory=list)
    new_actions: list[HumanAction] = Field(default_factory=list)
    covered_actions: list[CoveredFollowUp] = Field(default_factory=list)
    warning: str | None = None


def all_new(
    follow_ups: Sequence[FollowUp], warning: str | None = None, actions: Sequence[HumanAction] = ()
) -> DedupePlan:
    """File every follow-up and human action as new: the session did not run, or its answer is not used (`warning`)."""
    return DedupePlan(new=list(follow_ups), new_actions=list(actions), warning=warning)


def follow_up_marker(run_id: str, number: int) -> str:
    """Return the line ending the section follow-up `number` (from 1) of run `run_id` appended to an idea."""
    return f"<!-- fact:follow-up {run_id}/{number} -->"


def _task_line(task: OpenTask) -> str:
    title = " ".join(task.title.split())
    body = task.body_start.strip()
    if task.body_cut:
        body += "\n\n(the body goes on)"
    return f"### `{task.key}` ({task.state}): {title}\n\n{body or '(no body)'}"


def _items(heading: str, items: Sequence[FollowUp | HumanAction], start: int) -> str:
    return "\n\n".join(
        f"### {heading} {n}: {' '.join(f.title.split())}\n\n{f.body.strip() or '(no body)'}"
        for n, f in enumerate(items, start)
    )


def dedupe_context(follow_ups: Sequence[FollowUp], open_tasks: OpenTasks, actions: Sequence[HumanAction] = ()) -> str:
    """Build the session's `$context`: the follow-ups, the human actions numbered after them, then the open tasks."""
    items = f"## The run's follow-ups\n\n{_items('Follow-up', follow_ups, 1) or 'None.'}"
    if actions:
        items += f"\n\n## The run's human actions\n\n{_items('Human action', actions, len(follow_ups) + 1)}"
    tasks = "\n\n".join(_task_line(t) for t in open_tasks.tasks) or "No open task."
    if open_tasks.omitted:
        tasks += f"\n\n({open_tasks.omitted} older open tasks are not listed: fact lists at most the newest ones.)"
    return (
        f"{cut_text(items, FOLLOW_UPS_MAX_BYTES)}\n\n"
        f"## The project's open tasks\n\n{untrusted_block(OPEN_TASKS_SOURCE, tasks, OPEN_TASKS_MAX_BYTES)}"
    )


def parse_dedupe(result: StepResult, count: int, open_tasks: OpenTasks) -> list[DedupeDecision] | str:
    """
    Return one decision per item, in order, or why the answer is not used.

    The items are the follow-ups, then the human actions: `count` in all. It is not used when the session did not pass, the answer does not parse, a follow-up has no decision or two, a
    number is out of range, or a decision names a key the open tasks do not hold.
    """
    if result.outcome != StepOutcome.PASSED:
        return f"the dedupe session ended {result.outcome}: {result.summary}".strip()
    try:
        answer = DedupeAnswer.model_validate({"decisions": result.outputs.get("decisions")})
    except ValidationError as exc:
        return f"the dedupe session gave no valid answer: {exc.error_count()} errors"
    numbers = sorted(d.follow_up for d in answer.decisions)
    if numbers != list(range(1, count + 1)):
        return f"the dedupe session did not decide each of the {count} follow-ups and human actions exactly once"
    known = {t.key.lower() for t in open_tasks.tasks}
    unknown = [d.key for d in answer.decisions if d.decision != "new" and d.key.strip().lower() not in known]
    if unknown:
        return f"the dedupe session named tasks that are not open: {', '.join(k or '(none)' for k in unknown)}"
    return sorted(answer.decisions, key=lambda d: d.follow_up)


def sort_follow_ups(  # noqa: PLR0913 - what is sorted, and how it is named
    follow_ups: Sequence[FollowUp],
    decisions: Sequence[DedupeDecision],
    open_tasks: OpenTasks,
    *,
    run_id: str,
    origin: str,
    actions: Sequence[HumanAction] = (),
) -> DedupePlan:
    """
    Sort the follow-ups and human actions by the decisions `parse_dedupe` returned: new, appended or covered.

    A human action is new or covered only. `origin` names the run and its task (`[run](url) on [task](url)`), the heading of each appended section.
    """
    by_key = {t.key.lower(): t for t in open_tasks.tasks}
    new: list[FollowUp] = []
    appends: list[FollowUpAppend] = []
    covered: list[CoveredFollowUp] = []
    refused: list[str] = []
    for follow_up, decision in zip(follow_ups, decisions[: len(follow_ups)], strict=True):
        task = by_key.get(decision.key.strip().lower())
        if decision.decision == "covered" and task is not None:
            covered.append(CoveredFollowUp(title=follow_up.title, key=task.key, why=decision.why.strip()))
        elif decision.decision == "adds_to" and task is not None and task.state == "idea":
            marker = follow_up_marker(run_id, decision.follow_up)
            text = decision.text.strip() or follow_up.body.strip()
            title = " ".join(follow_up.title.split())
            section = f"## From {origin}\n\n### {title}\n\n{text}\n\n{marker}"
            appends.append(FollowUpAppend(key=task.key, title=follow_up.title, marker=marker, section=section))
        else:
            if decision.decision == "adds_to" and task is not None:
                refused.append(f"{follow_up.title} (`{task.key}` is {task.state}, not an idea)")
            new.append(follow_up)
    new_actions, covered_actions = _sort_actions(actions, decisions[len(follow_ups) :], by_key, refused)
    warning = "the dedupe session's appends were refused, filed as new: " + "; ".join(refused) if refused else None
    return DedupePlan(
        new=new,
        appends=appends,
        covered=covered,
        new_actions=new_actions,
        covered_actions=covered_actions,
        warning=warning,
    )


def _sort_actions(
    actions: Sequence[HumanAction],
    decisions: Sequence[DedupeDecision],
    by_key: dict[str, OpenTask],
    refused: list[str],
) -> tuple[list[HumanAction], list[CoveredFollowUp]]:
    """Split the human actions into new and covered; an `adds_to` on one is refused (added to `refused`): it is new."""
    new: list[HumanAction] = []
    covered: list[CoveredFollowUp] = []
    for action, decision in zip(actions, decisions, strict=True):
        task = by_key.get(decision.key.strip().lower())
        if decision.decision == "covered" and task is not None:
            covered.append(CoveredFollowUp(title=action.title, key=task.key, why=decision.why.strip()))
            continue
        if decision.decision == "adds_to":
            refused.append(f"{action.title} (a human action is never added to an idea)")
        new.append(action)
    return new, covered
