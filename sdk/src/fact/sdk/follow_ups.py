"""
The framework's `follow_ups` step, a component of the run: file what its agents left for later (`fact.core.follow_ups`).

A passed session's `follow_ups` answer is kept on the run (`remember`, called by `PullRequestSteps.remember`, as its
`assumptions` are), deduplicated by title; an answer that is not a valid follow-up (a `status`, `labels`, an unknown
field) is refused, never downgraded, and listed on the step. At the run's end, however it ended but a stop (a failed or
`needs_human` end and a Temporal failure escaping `steps()` included), the lifecycle runs `file` once. When the run kept
at least one follow-up, it first reads the project's open tasks (`read_open_tasks`) and, when there are any, runs the
read-only `dedupe` session in the stage `follow_ups` (`fact.sdk.follow_up_dedupe`: no setup, no checkpoint, no PR text,
never asking), which decides per follow-up `new`, `adds_to` an open idea or `covered` by an open task; a failure of
either (the session cut at a GitHub runner job's limit included), or an answer not used, files every follow-up as new
with the reason as the step's warning. Then the new follow-ups become one idea (`fact:idea`, no status, no other label),
`Follow-ups from <task title>`, whose body names the task, the run and its PRs, then holds one section per follow-up,
written by the `file_follow_ups` control activity (idempotent by the proposal's marker, so a retry creates nothing
twice), which also appends each `adds_to` to its idea's body (idempotent by the section's marker) and lists the covered
ones. So a run files at most one follow-up issue, whatever the number of items, none when nothing is new, and a person
gets at most one `task_filed`. What it created, and each idea it appended to (as edited), joins the run's `tasks`
output, so a run that only left follow-ups ends `succeeded`. Filing never fails the run: a failure is the step's
warning. A dry run files nothing, and runs no `dedupe` session: its follow-ups stay on the steps that answered them.

`FollowUpSteps` uses the run's `input`, `prs`, `follow_ups`, `rejected_follow_ups`, `next_attempt`, `activity`,
`agents.session`, `human.note_outcome` and `lifecycle.record_tasks`.
"""

from temporalio import workflow
from temporalio.exceptions import ActivityError

with workflow.unsafe.imports_passed_through():
    from fact.core.activity_contract import FILE_FOLLOW_UPS, READ_OPEN_TASKS
    from fact.core.enums import StepOutcome
    from fact.core.follow_ups import FileFollowUpsInput, FileFollowUpsResult, FollowUp, OpenTasks, OpenTasksInput
    from fact.core.proposal import Proposal, ProposedTask
    from fact.core.tasks.base import parse_key
    from fact.core.types import PRRef, RunInput, StepResult
    from fact.sdk.component import Component
    from fact.sdk.follow_up_dedupe import (
        DEDUPE_PROMPT,
        DedupePlan,
        all_new,
        dedupe_context,
        parse_dedupe,
        sort_follow_ups,
    )
    from fact.sdk.outcomes import RunEnded
    from pydantic import ValidationError

FOLLOW_UPS_STAGE = "follow_ups"
FOLLOW_UPS_REF = "follow-ups"  # the one idea's ref in its proposal
TITLE_MAX_CHARS = 256  # `ProposedTask.title`'s limit


class FollowUpSteps(Component):
    filed: bool = False  # `file` ran: once per run

    def remember(self, result: StepResult) -> None:
        """Keep the follow-ups a passed session answered, but one whose title the run already holds."""
        run = self.run
        kept, rejected = follow_ups_output(result)
        titles = {_title_key(f.title) for f in run.follow_ups}
        for follow_up in kept:
            if _title_key(follow_up.title) not in titles:
                titles.add(_title_key(follow_up.title))
                run.follow_ups.append(follow_up)
        run.rejected_follow_ups += [r for r in rejected if r not in run.rejected_follow_ups]

    async def file(self) -> None:
        """Check the run's follow-ups against the open tasks, then file what is new as one idea, once."""
        run = self.run
        if self.filed or not (run.follow_ups or run.rejected_follow_ups):
            return
        if run.input.dry:  # writes no task: the follow-ups stay recorded on the steps that answered them
            self.filed = True
            return
        self.filed = True
        plan = await self._dedupe(list(run.follow_ups)) if run.follow_ups else DedupePlan()
        attempt = run.next_attempt(FOLLOW_UPS_STAGE, deadline=False)  # control activities only: no job limit
        spec = FileFollowUpsInput(
            run_id=run.input.run_id,
            project=run.input.project,
            stage_id=FOLLOW_UPS_STAGE,
            attempt=attempt,
            proposal=follow_up_proposal(plan.new, run.input, run.prs) if plan.new else None,
            appends=plan.appends,
            covered=plan.covered,
            rejected=list(run.rejected_follow_ups),
            dedupe_warning=plan.warning,
        )
        try:
            result = await run.activity(FILE_FOLLOW_UPS, spec, FileFollowUpsResult)
        except ActivityError as exc:
            workflow.logger.warning("follow-ups of run %s not filed: %s", spec.run_id, exc.cause or exc)
            return
        run.human.note_outcome(FOLLOW_UPS_STAGE, attempt, StepOutcome.PASSED)
        if result.warning is not None:
            workflow.logger.warning("run %s: %s", spec.run_id, result.warning)
        if result.created or result.appended:
            await run.lifecycle.record_tasks(result.created, result.appended)

    async def _dedupe(self, follow_ups: list[FollowUp]) -> DedupePlan:
        """Sort the follow-ups by the `dedupe` session's answer; every one new when it cannot be had or used."""
        run = self.run
        spec = OpenTasksInput(run_id=run.input.run_id, project=run.input.project)
        try:
            found = await run.activity(READ_OPEN_TASKS, spec, OpenTasks)
        except ActivityError as exc:
            return all_new(follow_ups, f"the open tasks could not be read: {exc.cause or exc}")
        own = run.input.task.key.lower()  # the run's own task: what it did is not a follow-up's cover
        open_tasks = found.model_copy(update={"tasks": [t for t in found.tasks if t.key.lower() != own]})
        if not open_tasks.tasks:
            return all_new(follow_ups)
        context = dedupe_context(follow_ups, open_tasks)
        try:
            result = await run.agents.session(
                FOLLOW_UPS_STAGE, DEDUPE_PROMPT, context, pr_text=False, ask=False, writes=False, set_up=False
            )
        except ActivityError as exc:  # timed out, interrupted twice, or the step could not start
            return all_new(follow_ups, f"the dedupe session failed: {exc.cause or exc}")
        except RunEnded as end:  # a GitHub runner job's limit (or deadline margin): filing goes on, the run's end stays
            return all_new(follow_ups, f"the dedupe session ended: {end.result.summary}")
        decisions = parse_dedupe(result, len(follow_ups), open_tasks)
        if isinstance(decisions, str):
            return all_new(follow_ups, decisions)
        origin = _origin_link(run.input)
        return sort_follow_ups(follow_ups, decisions, open_tasks, run_id=run.input.run_id, origin=origin)


def follow_ups_output(result: StepResult) -> tuple[list[FollowUp], list[str]]:
    """Return the valid `follow_ups` an agent step answered, and a line per answer that is not one."""
    value = result.outputs.get("follow_ups")
    if not isinstance(value, list):
        return [], []
    kept: list[FollowUp] = []
    rejected: list[str] = []
    for item in value:
        try:
            kept.append(FollowUp.model_validate(item))
        except ValidationError as exc:
            title = item.get("title") if isinstance(item, dict) else None
            errors = "; ".join(f"{'.'.join(map(str, e['loc'])) or 'value'}: {e['msg']}" for e in exc.errors())
            rejected.append(f"{title.strip() if isinstance(title, str) and title.strip() else '(no title)'} ({errors})")
    return kept, rejected


def follow_up_proposal(follow_ups: list[FollowUp], run_input: RunInput, prs: list[PRRef]) -> Proposal:
    """Return the proposal of the one idea holding every follow-up, in order, its body naming the task, run and PRs."""
    task = run_input.task
    title = f"Follow-ups from {' '.join(task.title.split()) or task.key}"
    sections = [f"## {' '.join(f.title.split())}\n\n{f.body.strip()}".rstrip() for f in follow_ups]
    body = "\n\n".join([_origin(run_input, prs), *sections])
    idea = ProposedTask(ref=FOLLOW_UPS_REF, title=title[:TITLE_MAX_CHARS], body=body, idea=True)
    return Proposal(create=[idea])


def _origin_link(run_input: RunInput) -> str:
    """Return the run (linked) on the task (linked when it has a URL): `[run-7](url) on [T (`key`)](url)`."""
    task = run_input.task
    url = _task_url(task.key)
    named = f"{' '.join(task.title.split())} (`{task.key}`)" if task.title.strip() else f"`{task.key}`"
    task_part = f"[{named}]({url})" if url else named
    run = f"[{run_input.run_id}]({run_input.run_url})" if run_input.run_url else f"`{run_input.run_id}`"
    return f"{run} on {task_part}"


def _origin(run_input: RunInput, prs: list[PRRef]) -> str:
    """Return the body's first line: the task (linked when it has a URL), the run (linked) and its PRs."""
    line = f"Left by fact run {_origin_link(run_input)}."
    if prs:
        line += f" {'PR' if len(prs) == 1 else 'PRs'}: " + ", ".join(pr.url for pr in prs) + "."
    return line


def _task_url(key: str) -> str | None:
    """Return the tracker page of the task `key`, or `None` for an internal task, which has none."""
    try:
        parsed = parse_key(key)
    except ValueError:
        return None
    return f"https://github.com/{parsed.repo}/issues/{parsed.id}" if parsed.repo else None


def _title_key(title: str) -> str:
    return " ".join(title.split()).casefold()
