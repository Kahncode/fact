"""
The framework's `follow_ups` step, a component of the run: file what its agents left for later (`fact.core.follow_ups`).

A passed session's `follow_ups` answer is kept on the run (`remember`, called by `PullRequestSteps.remember`, as its
`assumptions` are), deduplicated by title; an answer that is not a valid follow-up (a `ready` status, a label other
than `type:*` or `complexity:*`) is refused, never downgraded, and listed on the step. At the run's end, however it
ended but a stop (a failed or `needs_human` end and a Temporal failure escaping `steps()` included), the lifecycle runs
`file` once: at most `MAX_FOLLOW_UPS` become one `Proposal` of planned tasks or ideas,
each body naming the run and linking its PRs, written by the `file_follow_ups` control activity (idempotent by the
proposal's marker, so a retry creates nothing twice); the rest are listed on the step as not created. What it created
joins the run's `tasks` output, so a run that only left follow-ups ends `succeeded`. Filing never fails the run: a
failure is the step's warning.

`FollowUpSteps` uses the run's `input`, `prs`, `follow_ups`, `rejected_follow_ups`, `next_attempt`, `activity`,
`human.note_outcome` and `lifecycle.record_tasks`.
"""

from temporalio import workflow
from temporalio.exceptions import ActivityError

with workflow.unsafe.imports_passed_through():
    from fact.core.activity_contract import FILE_FOLLOW_UPS
    from fact.core.enums import StepOutcome
    from fact.core.follow_ups import MAX_FOLLOW_UPS, FileFollowUpsInput, FileFollowUpsResult, FollowUp
    from fact.core.proposal import Proposal, ProposedTask
    from fact.core.types import PRRef, RunInput, StepResult
    from fact.sdk.component import Component
    from pydantic import ValidationError

FOLLOW_UPS_STAGE = "follow_ups"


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
        """File the run's follow-ups as planned tasks or ideas, once; a failure is only a warning."""
        run = self.run
        if self.filed or not (run.follow_ups or run.rejected_follow_ups):
            return
        self.filed = True
        attempt = run.next_attempt(FOLLOW_UPS_STAGE)
        spec = FileFollowUpsInput(
            run_id=run.input.run_id,
            project=run.input.project,
            stage_id=FOLLOW_UPS_STAGE,
            attempt=attempt,
            proposal=follow_up_proposal(run.follow_ups[:MAX_FOLLOW_UPS], run.input, run.prs),
            not_created=[f.title for f in run.follow_ups[MAX_FOLLOW_UPS:]],
            rejected=list(run.rejected_follow_ups),
        )
        try:
            result = await run.activity(FILE_FOLLOW_UPS, spec, FileFollowUpsResult)
        except ActivityError as exc:
            workflow.logger.warning("follow-ups of run %s not filed: %s", spec.run_id, exc.cause or exc)
            return
        run.human.note_outcome(FOLLOW_UPS_STAGE, attempt, StepOutcome.PASSED)
        if result.warning is not None:
            workflow.logger.warning("run %s: %s", spec.run_id, result.warning)
        if result.created:
            await run.lifecycle.record_tasks(result.created, [])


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
    """Return the proposal of planned tasks and ideas the follow-ups make, each body naming the run and its PRs."""
    footer = _footer(run_input, prs)
    return Proposal(
        create=[
            ProposedTask(
                ref=f"follow-up-{i}",
                title=f.title,
                body=f"{f.body.rstrip()}\n\n{footer}" if f.body.strip() else footer,
                labels=list(f.labels),
                idea=f.status == "idea",
            )
            for i, f in enumerate(follow_ups, start=1)
        ]
    )


def _footer(run_input: RunInput, prs: list[PRRef]) -> str:
    run = f"[{run_input.run_id}]({run_input.run_url})" if run_input.run_url else f"`{run_input.run_id}`"
    line = f"Left by fact run {run} on {run_input.task.key}."
    if prs:
        line += " PR: " + ", ".join(pr.url for pr in prs) + "."
    return f"---\n\n{line}"


def _title_key(title: str) -> str:
    return " ".join(title.split()).casefold()
