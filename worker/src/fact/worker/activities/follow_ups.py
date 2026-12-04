"""
`file_follow_ups`: the framework's `follow_ups` step, filing what a run's agents left for later (`fact.core.follow_ups`).

It writes the run's follow-ups, one idea holding them all (`FileFollowUpsInput` refuses anything else), through the
project's task source as `apply_proposal` does (`fact.core.tasks.proposals.apply`), idempotent by the proposal's
marker, then hydrates it. It is reported as the `follow_ups` step with what it created (by ref, and its key as
`tasks.created`, which the step panel lists) and the answers that were not valid follow-ups (`rejected`) in its
outputs; with no proposal (every answer was refused) it only lists those.
Once created, the idea sends one `task_filed` notification, as an unattended Apply does (`apply_proposal`'s
`_notify_filed`: same title, body, link and dedupe key `<run id>:task_filed:<task key>`, so a retry sends no second
one), always, since no person files a follow-up; best effort, a failure logs and never changes the step.
Filing is bookkeeping: a failure to create is the step's `warning`, never an error, so it never fails the run.
"""

from collections.abc import Mapping
from pathlib import Path

import httpx
from fact.core.activity_contract import FILE_FOLLOW_UPS, FileFollowUpsInput, FileFollowUpsResult
from fact.core.enums import StepExecutor, StepOutcome
from fact.core.logging import bind_run, get_logger
from fact.core.settings import Settings
from fact.core.tasks.proposals import apply
from fact.worker.activities.apply_proposal import ApplyProposalActivities
from fact.worker.registry import Registry
from fact.worker.reporting import StepReporter
from temporalio import activity

log = get_logger(__name__)


class FollowUpActivities(ApplyProposalActivities):
    """`apply_proposal`'s way to the task source, reported as a step of its own."""

    def __init__(
        self,
        reporter: StepReporter,
        settings: Settings | None = None,
        http_client: httpx.AsyncClient | None = None,
        registry: Registry | None = None,
        checkouts: Mapping[str, Path] | None = None,
    ) -> None:
        super().__init__(settings, http_client, registry, checkouts)
        self._reporter = reporter

    @activity.defn(name=FILE_FOLLOW_UPS)
    async def file_follow_ups(self, spec: FileFollowUpsInput) -> FileFollowUpsResult:
        with bind_run(spec.run_id):
            tasks = spec.proposal.create if spec.proposal is not None else []
            inputs = {"follow_ups": [task.title for task in tasks], "rejected": spec.rejected}
            reporting = self._reporter.step(
                spec.run_id, spec.stage_id, StepExecutor.GITHUB, spec.attempt, inputs=inputs
            )
            async with reporting as step:
                created, problem = await self._create(spec)
                await self._notify_filed(spec.run_id, spec.project, tasks, created)
                problems = _problems(spec, problem)
                for line in problems:
                    step.log(line)
                warning = "; ".join(problems) or None
                outputs: dict[str, object] = {"created": created, "rejected": spec.rejected}
                if created:  # as an Apply records them on its step: the step panel's Tasks
                    outputs["tasks"] = {"created": list(created.values()), "edited": []}
                if warning is not None:
                    outputs["warning"] = warning
                step.finish(StepOutcome.PASSED, _summary(created), outputs=outputs)
            log.info("follow_ups_filed", created=len(created), warning=warning)
            return FileFollowUpsResult(created=created, warning=warning)

    async def _create(self, spec: FileFollowUpsInput) -> tuple[dict[str, str], str | None]:
        """Write the follow-up idea; return its key by ref and what went wrong: why it was not created."""
        if spec.proposal is None:
            return {}, None
        try:
            writer = await self._writer(spec.project)
            result = await apply(writer, spec.proposal, spec.run_id)
        except Exception as exc:  # noqa: BLE001 - filing is bookkeeping: whatever failed is the step's warning
            log.warning("follow_ups_not_created", error=str(exc))
            return {}, f"the follow-ups could not be created: {exc}"
        for key in result.created.values():
            await self._hydrate(key)
        return result.created, result.dropped_text()


def _problems(spec: FileFollowUpsInput, problem: str | None) -> list[str]:
    problems = [problem] if problem else []
    if spec.rejected:
        problems.append(f"{len(spec.rejected)} answers were not valid follow-ups: " + "; ".join(spec.rejected))
    return problems


def _summary(created: dict[str, str]) -> str:
    if not created:
        return "No follow-up filed."
    return f"Filed the follow-ups as {', '.join(created.values())}."
