"""
`fire_schedule`, the built-in workflow a scheduled task's Temporal Schedule starts at each fire.

It is served with fact's other built-in workflows (`builtin_versions.py`), on `builtin-<project>` in the namespace of the
project the task is of, by the project's own runner: a project with no runner connected fires once one connects. Its one
control activity, `fire_scheduled_task`, tells the API the task is due (`POST /tasks/{key}/fire`) with the runner's pool
tokens, which the API accepts for a task of their projects alone; the API then fills the project's pool through
`start_ready`, so the project workflow starts the way every task starts (`start_next`) and never from here. It
has no run and holds no state. A fire while the task is due changes nothing. A key the API does not know (its file
deleted since) fails at once: the next task sync deletes its Schedule.
"""

from fact.core.api_paths import api_path
from fact.worker.factory_api import accepted
from temporalio import activity, workflow
from temporalio.common import RetryPolicy
from temporalio.exceptions import ApplicationError

with workflow.unsafe.imports_passed_through():
    from urllib.parse import quote

    import httpx
    from fact.core.activity_contract import CONTROL_QUEUE, FIRE_SCHEDULE, FIRE_SCHEDULED_TASK
    from fact.core.activity_specs import HEARTBEAT_TIMEOUT, spec_for
    from fact.core.logging import get_logger

log = get_logger(__name__)

NOT_FOUND = 404


@workflow.defn(name=FIRE_SCHEDULE)
class FireSchedule:
    @workflow.run
    async def run(self, key: str) -> None:
        spec = spec_for(FIRE_SCHEDULED_TASK)
        await workflow.execute_activity(
            FIRE_SCHEDULED_TASK,
            key,
            task_queue=CONTROL_QUEUE,
            start_to_close_timeout=spec.max_duration,
            heartbeat_timeout=HEARTBEAT_TIMEOUT,
            retry_policy=RetryPolicy(
                initial_interval=spec.retry.initial_interval,
                maximum_interval=spec.retry.maximum_interval,
                maximum_attempts=spec.retry.maximum_attempts,
            ),
        )


class FireActivities:
    """`http`: the runner's own client, with its pool tokens: a fire acts for no run, so it has no run token."""

    def __init__(self, api_url: str, http: httpx.AsyncClient) -> None:
        self._base = api_path(api_url)
        self._http = http

    @activity.defn(name=FIRE_SCHEDULED_TASK)
    async def fire_scheduled_task(self, key: str) -> None:
        response = await self._http.post(f"{self._base}/tasks/{quote(key, safe=':/')}/fire")
        if response.status_code == NOT_FOUND:
            log.warning("fire_unknown_task", key=key)
            msg = f"the API has no scheduled task {key}"
            raise ApplicationError(msg, non_retryable=True)
        fired = accepted(f"firing task {key}", response).json()
        log.info("scheduled_task_fired", key=key, due_since=fired.get("due_since"), ignored=fired.get("ignored", False))
