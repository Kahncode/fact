"""
Every activity attempt has a request id, on its log lines and on every call it makes to the API.

The API logs the id it is sent (`X-Request-ID`, `fact.core.request_ids.forward_request_id`), so one search finds both
sides of a call. The id says whose call it is, `<run id>.<activity>.<activity id>.<attempt>`, so the API's line alone
names the run and the activity. Nothing of it goes through Temporal.
"""

from typing import Any

from fact.core.request_ids import REQUEST_ID_KEY
from structlog.contextvars import bound_contextvars
from temporalio import activity
from temporalio.worker import ActivityInboundInterceptor, ExecuteActivityInput, Interceptor


class _Inbound(ActivityInboundInterceptor):
    async def execute_activity(self, input: ExecuteActivityInput) -> Any:  # noqa: A002, ANN401 - Temporal's signature
        info = activity.info()
        # an activity of no run (a schedule's fire) is named by its workflow's execution
        run_id = getattr(input.args[0], "run_id", None) if input.args else None
        request_id = f"{run_id or info.workflow_run_id}.{info.activity_type}.{info.activity_id}.{info.attempt}"
        with bound_contextvars(**{REQUEST_ID_KEY: request_id}):
            return await super().execute_activity(input)


class RequestIdInterceptor(Interceptor):
    """Bind each activity attempt's request id; first of a worker's interceptors, so the others' calls have it too."""

    def intercept_activity(self, next: ActivityInboundInterceptor) -> ActivityInboundInterceptor:  # noqa: A002
        return _Inbound(next)
