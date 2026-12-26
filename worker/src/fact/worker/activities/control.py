"""
Control activities: bookkeeping a workflow needs around its steps.

- `record_run_started` and `record_run_finished`: move the run row through the runs API; the start also records the
  fact version, the workflow's stage manifest, and the worker version the run is pinned to with its config version
  and home SHA. Those two come from the project version whose activity workers these are (`activity_workers.py`): a
  run's activities run on its build.
- `record_run_slot`: give the run's pool slot back before a long wait, or ask for one once it has work again
  (`POST /runs/{id}/slot`); it returns whether the run holds one now (else the `slot_granted` signal brings it).
- `read_pool_hold`: before a step that needs the runner, whether the run's pool's pause holds it
  (`GET /runs/{id}/pool-hold`, `fact.sdk.pool_holds`); it returns the hold, none when the run may go on.
- `pause_misconfigured_pool`: a step raised a runner configuration error: pause the run's pool until a person resumes it
  (`POST /runs/{id}/runner-configuration-error`), with the home's SHA when a code error's file is the home's own; sending the same error again changes nothing, so a retry is harmless.
- `record_output`: store what the run produced (a change set and its state), by run and key; recording it again
  replaces it, so a retry is harmless.
- `record_message`: a message joins the task's conversation (`fact.core.conversation`), by run and key; recording it
  again changes nothing, so a retry is harmless.
- `record_step_outcome`: correct the outcome a step activity reported, when the workflow finds it did not pass (a
  `Script` whose result does not match its output model), or its outputs alone (the tasks an Apply filed after it
  ended, an interactive turn's phase timings, `outputs.timings`, which it also logs as one `interactive_turn_timing`
  event with the run's project and workflow, `fact.core.turn_timings`); patching it again changes nothing.
- `record_step_instructions`: every instruction an agent step's session received, once the step ended, when some
  reached it while it ran (`fact.sdk.agents`); the list replaces the row's, so a retry is harmless.
"""

import asyncio
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
from fact.core.activity_contract import (
    PAUSE_MISCONFIGURED_POOL,
    READ_POOL_HOLD,
    RECORD_MESSAGE,
    RECORD_OUTPUT,
    RECORD_RUN_FINISHED,
    RECORD_RUN_SLOT,
    RECORD_RUN_STARTED,
    RECORD_STEP_INSTRUCTIONS,
    RECORD_STEP_OUTCOME,
)
from fact.core.activity_inputs import (
    MisconfiguredPoolInput,
    PoolHoldInput,
    RecordOutputInput,
    RunFinishedInput,
    RunSlotInput,
    RunStartedInput,
)
from fact.core.conversation import RecordMessageInput
from fact.core.enums import RunStatus
from fact.core.logging import bind_run, get_logger
from fact.core.pool_pause import PoolHoldAnswer
from fact.core.project_extends import FACT_DIR
from fact.core.slot_grants import RunSlotAnswer
from fact.core.step_inputs import StepInstructionsInput, StepOutcomeInput
from fact.core.turn_timings import TIMING_EVENT, TIMINGS_KEY
from fact.core.version import VERSION
from temporalio import activity
from temporalio.exceptions import ApplicationError

log = get_logger(__name__)

API_PREFIX = "/api/v1"
SERVER_ERROR = 500


def _non_retryable(message: str) -> ApplicationError:
    return ApplicationError(message, non_retryable=True)


class ControlActivities:
    def __init__(
        self,
        api_base_url: str,
        http_client: httpx.AsyncClient,
        *,
        home_sha: str | None = None,
        config_version: str | None = None,
        home_clone: Path | None = None,
    ) -> None:
        """
        `home_sha` and `config_version`: the project version these activities serve, recorded with its runs.

        `home_clone`: the home checked out at `home_sha`; None where no `.fact/` file of the version is the home's.
        """
        self._base = api_base_url.rstrip("/") + API_PREFIX
        self._http = http_client
        self._home_sha = home_sha
        self._config_version = config_version
        self._home_clone = home_clone

    @activity.defn(name=RECORD_RUN_STARTED)
    async def record_run_started(self, spec: RunStartedInput) -> None:
        body: dict[str, Any] = {"status": RunStatus.RUNNING, "started_at": _now(), "fact_version": VERSION}
        if spec.manifest is not None:
            body["manifest"] = [entry.model_dump(mode="json") for entry in spec.manifest]
        if spec.worker_version:
            body |= {
                "worker_version": spec.worker_version,
                "home_sha": self._home_sha,
                "config_version": self._config_version,
            }
        await self._patch_run(spec.run_id, body)

    @activity.defn(name=RECORD_RUN_FINISHED)
    async def record_run_finished(self, spec: RunFinishedInput) -> None:
        body: dict[str, Any] = {"status": RunStatus.FINISHED, "outcome": spec.outcome, "ended_at": _now()}
        if spec.end is not None:  # which stage ended it and how, for the held card
            body["end"] = spec.end.model_dump(mode="json")
        await self._patch_run(spec.run_id, body)

    @activity.defn(name=RECORD_RUN_SLOT)
    async def record_run_slot(self, spec: RunSlotInput) -> RunSlotAnswer:
        body = {"ask": spec.ask, "past_cap": spec.past_cap}
        response = await self._send(spec.run_id, "post", f"{self._base}/runs/{spec.run_id}/slot", body)
        found = response.json()
        answer = RunSlotAnswer(holds_slot=bool(found["holds_slot"]), granted=found.get("granted"))
        with bind_run(spec.run_id):
            log.info("run_slot_asked" if spec.ask else "run_slot_released", holds_slot=answer.holds_slot)
        return answer

    @activity.defn(name=READ_POOL_HOLD)
    async def read_pool_hold(self, spec: PoolHoldInput) -> PoolHoldAnswer:
        response = await self._send(spec.run_id, "get", f"{self._base}/runs/{spec.run_id}/pool-hold")
        answer = PoolHoldAnswer.model_validate(response.json())
        if answer.hold is not None:
            with bind_run(spec.run_id):
                log.info("run_held_by_pool", pool=answer.hold.pool, detail=answer.hold.detail)
        return answer

    @activity.defn(name=PAUSE_MISCONFIGURED_POOL)
    async def pause_misconfigured_pool(self, spec: MisconfiguredPoolInput) -> None:
        body = spec.model_dump(mode="json", exclude={"run_id"})
        body["home_sha"] = await asyncio.to_thread(self._home_sha_holding, spec.file)
        await self._send(spec.run_id, "post", f"{self._base}/runs/{spec.run_id}/runner-configuration-error", body)
        with bind_run(spec.run_id):
            log.warning("pool_misconfigured", machine=spec.machine, stage=spec.stage_id, reason=spec.reason)

    def _home_sha_holding(self, file: str | None) -> str | None:
        """Return the home's SHA when `file` is a `.fact/` file of its own, not one of a base or of fact."""
        if self._home_clone is None or file is None or not file.startswith(f"{FACT_DIR}/"):
            return None
        return self._home_sha if (self._home_clone / file).is_file() else None

    @activity.defn(name=RECORD_OUTPUT)
    async def record_output(self, spec: RecordOutputInput) -> None:
        output = spec.output
        body = output.model_dump(mode="json", exclude={"key"})
        await self._send(spec.run_id, "put", f"{self._base}/runs/{spec.run_id}/outputs/{output.key}", body)
        with bind_run(spec.run_id):
            log.info("output_recorded", key=output.key, output_type=output.output_type, state=output.state)

    @activity.defn(name=RECORD_MESSAGE)
    async def record_message(self, spec: RecordMessageInput) -> None:
        body = spec.model_dump(mode="json", exclude={"run_id", "key"})
        await self._send(spec.run_id, "put", f"{self._base}/runs/{spec.run_id}/messages/{spec.key}", body)
        with bind_run(spec.run_id):
            log.info("message_recorded", key=spec.key, author_type=spec.author_type, source=spec.source)

    @activity.defn(name=RECORD_STEP_OUTCOME)
    async def record_step_outcome(self, spec: StepOutcomeInput) -> None:
        outputs = spec.outputs
        timings = None if spec.timings is None else spec.timings.model_dump(mode="json", exclude_none=True)
        if timings is not None:
            outputs = {**outputs, TIMINGS_KEY: timings}
        body: dict[str, Any] = {"outputs": outputs}
        if spec.outcome is not None:
            body["outcome"] = spec.outcome
        if spec.changes_ref is not None:
            body["changes_ref"] = spec.changes_ref
        await self._send(spec.run_id, "patch", f"{self._base}/steps/{spec.step_id}", body)
        with bind_run(spec.run_id, spec.step_id):
            log.info("step_outcome_recorded", outcome=spec.outcome)
            if timings is not None:  # an interactive turn's, aggregated from the logs
                workflow = activity.info().workflow_type if activity.in_activity() else None
                log.info(TIMING_EVENT, project=spec.project, workflow=workflow, **timings)

    @activity.defn(name=RECORD_STEP_INSTRUCTIONS)
    async def record_step_instructions(self, spec: StepInstructionsInput) -> None:
        body = {"instructions": [each.model_dump(mode="json") for each in spec.instructions]}
        await self._send(spec.run_id, "patch", f"{self._base}/steps/{spec.step_id}", body)
        with bind_run(spec.run_id, spec.step_id):
            log.info("step_instructions_recorded", count=len(spec.instructions))

    async def _patch_run(self, run_id: str, body: dict[str, Any]) -> None:
        await self._send(run_id, "patch", f"{self._base}/runs/{run_id}", body)
        with bind_run(run_id):
            log.info("run_recorded", **{k: str(v) for k, v in body.items()})

    async def _send(self, run_id: str, method: str, url: str, body: dict[str, Any] | None = None) -> httpx.Response:
        """Send `body`; a 4xx will not get better on retry, anything else is left to the activity's retry policy."""
        try:
            response = await self._http.request(method, url, json=body)
            response.raise_for_status()
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code < SERVER_ERROR:
                msg = f"runs API refused the update of run {run_id}: {exc.response.status_code} {exc.response.text}"
                raise _non_retryable(msg) from exc
            raise
        return response


def _now() -> str:
    return datetime.now(UTC).isoformat()
