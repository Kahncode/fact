"""
The run's experiments inside any activity: `run_experiments()`, with no activity input carrying them.

The workflow worker adds them to every activity call as the `EXPERIMENTS_HEADER` header
(`fact.sdk.experiments.ExperimentsInterceptor`); `ExperimentsInterceptor`, passed to every activity worker, reads
that header and keeps the experiments in a context variable for the attempt. An activity, a harness adapter or any
helper it calls reads them through `run_experiments()`.
"""

from contextvars import ContextVar
from typing import Any

from fact.core.experiments import EXPERIMENTS_HEADER, RunExperiments, load
from temporalio import activity
from temporalio.worker import ActivityInboundInterceptor, ExecuteActivityInput, Interceptor

_current: ContextVar[RunExperiments | None] = ContextVar("fact_run_experiments", default=None)


def run_experiments() -> RunExperiments:
    """Return the experiments of the run whose activity is running; `{}` with only defaults or outside an activity."""
    return _current.get() or {}


def _from_headers(input: ExecuteActivityInput) -> RunExperiments:  # noqa: A002 - Temporal's name
    payload = input.headers.get(EXPERIMENTS_HEADER)
    if payload is None:
        return {}
    return load(activity.payload_converter().from_payload(payload, dict))


class _Inbound(ActivityInboundInterceptor):
    async def execute_activity(self, input: ExecuteActivityInput) -> Any:  # noqa: A002, ANN401 - Temporal's signature
        token = _current.set(_from_headers(input))
        try:
            return await super().execute_activity(input)
        finally:
            _current.reset(token)


class ExperimentsInterceptor(Interceptor):
    """Expose each activity's run experiments, from its header, through `run_experiments()`."""

    def intercept_activity(self, next: ActivityInboundInterceptor) -> ActivityInboundInterceptor:  # noqa: A002
        return _Inbound(next)
