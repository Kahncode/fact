"""
`fire_schedule`, the one factory workflow: a scheduled task's Temporal Schedule starts it at each fire.

It runs one control activity, `fire_scheduled_task`, which tells the API the task is due (`POST /tasks/{key}/fire`);
the API then fills the project's pool through `start_project_pool`, so the project workflow starts the way every task
starts (`start_next`) and never from here. It holds no state, and is served unversioned on `FACTORY_QUEUE` by the
current control worker (`factory_worker.py`), so no upgrade drains it.
"""

from temporalio import workflow
from temporalio.common import RetryPolicy

with workflow.unsafe.imports_passed_through():
    from fact.core.activity_contract import (
        FACTORY_QUEUE,
        FIRE_SCHEDULE,
        FIRE_SCHEDULED_TASK,
        HEARTBEAT_TIMEOUT,
        spec_for,
    )


@workflow.defn(name=FIRE_SCHEDULE)
class FireSchedule:
    @workflow.run
    async def run(self, key: str) -> None:
        spec = spec_for(FIRE_SCHEDULED_TASK)
        await workflow.execute_activity(
            FIRE_SCHEDULED_TASK,
            key,
            task_queue=FACTORY_QUEUE,
            start_to_close_timeout=spec.max_duration,
            heartbeat_timeout=HEARTBEAT_TIMEOUT,
            retry_policy=RetryPolicy(
                initial_interval=spec.retry.initial_interval,
                maximum_interval=spec.retry.maximum_interval,
                maximum_attempts=spec.retry.maximum_attempts,
            ),
        )
