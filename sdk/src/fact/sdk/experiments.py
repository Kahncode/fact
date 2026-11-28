"""
The run's experiments on every activity it calls: the `EXPERIMENTS_HEADER` Temporal header.

Workflow code reads them from its input (`FactWorkflow.experiments`). Activities get them with no step passing them:
`ExperimentsInterceptor`, registered on every workflow worker, keeps the experiments of the run's `RunInput` and adds
them as a header to each activity it schedules; the worker reads the header back (`fact.worker.experiments`). A run
whose experiments are `{}` sends no header.
"""

from typing import Any

from temporalio import workflow
from temporalio.worker import (
    ExecuteWorkflowInput,
    Interceptor,
    StartActivityInput,
    WorkflowInboundInterceptor,
    WorkflowInterceptorClassInput,
    WorkflowOutboundInterceptor,
)

with workflow.unsafe.imports_passed_through():
    from fact.core.experiments import EXPERIMENTS_HEADER, RunExperiments, dump
    from fact.core.types import RunInput


class _Run:
    def __init__(self) -> None:
        self.experiments: RunExperiments = {}


class _Outbound(WorkflowOutboundInterceptor):
    def __init__(self, nxt: WorkflowOutboundInterceptor, run: _Run) -> None:
        super().__init__(nxt)
        self._run = run

    def start_activity(self, input: StartActivityInput) -> workflow.ActivityHandle[Any]:  # noqa: A002 - Temporal's
        if self._run.experiments:
            payload = workflow.payload_converter().to_payload(dump(self._run.experiments))
            input.headers = {**input.headers, EXPERIMENTS_HEADER: payload}
        return super().start_activity(input)


class _Inbound(WorkflowInboundInterceptor):
    def __init__(self, nxt: WorkflowInboundInterceptor) -> None:
        super().__init__(nxt)
        self._run = _Run()

    def init(self, outbound: WorkflowOutboundInterceptor) -> None:
        super().init(_Outbound(outbound, self._run))

    async def execute_workflow(self, input: ExecuteWorkflowInput) -> Any:  # noqa: A002, ANN401 - Temporal's
        run_input = next((a for a in input.args if isinstance(a, RunInput)), None)
        if run_input is not None:
            self._run.experiments = run_input.experiments
        return await super().execute_workflow(input)


class ExperimentsInterceptor(Interceptor):
    """Add the run's experiments to every activity its workflow schedules."""

    def workflow_interceptor_class(
        self,
        input: WorkflowInterceptorClassInput,  # noqa: A002, ARG002 - Temporal's signature
    ) -> type[WorkflowInboundInterceptor]:
        return _Inbound
