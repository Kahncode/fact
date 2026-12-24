"""A fake Temporal client's `route` hook: `fact.hook` answered at once, as a project's workflow worker would."""

import json
from collections.abc import AsyncIterator, Callable
from datetime import timedelta
from typing import Any

from fact.core.hooks import HOOK_WORKFLOW, HookInput, HookOutput, TaskInfo
from temporalio.api.deployment.v1 import RoutingConfig, WorkerDeploymentInfo, WorkerDeploymentVersion
from temporalio.api.enums.v1 import EventType
from temporalio.api.history.v1 import HistoryEvent
from temporalio.api.workflowservice.v1 import DescribeWorkerDeploymentRequest, DescribeWorkerDeploymentResponse
from temporalio.client import WorkflowFailureError
from temporalio.exceptions import ApplicationError

BUILD_ID = "f" * 12 + "+config"  # the build id the fake's version answers with


def route_raises(message: str, build_id: str = BUILD_ID) -> WorkflowFailureError:
    """Return what `execute_workflow` raises when the hook raised, as `fact.hook` fails."""
    return WorkflowFailureError(cause=ApplicationError(message, build_id, type="HookError", non_retryable=True))


class FakeRoute:
    """
    `execute_workflow` for `fact.hook`: answers `route(task)`'s workflow name, or raises what it returns.

    `routed` records each task routed and `calls` its call's workflow id, `route` decides (every task to `standard` by
    default). It is its own `workflow_service`, whose current version is `build_id`.
    """

    build_id = BUILD_ID
    namespace = "test"
    taken = True  # a worker took the call, so a timeout is the hook's

    def __init__(self) -> None:
        self.routed: list[TaskInfo] = []
        self.calls: list[str] = []
        self.workflow_service: Any = self
        self.route: Callable[[TaskInfo], str | BaseException] = lambda _task: "standard"

    async def describe_worker_deployment(
        self, _request: DescribeWorkerDeploymentRequest
    ) -> DescribeWorkerDeploymentResponse:
        current = WorkerDeploymentVersion(build_id=self.build_id)
        info = WorkerDeploymentInfo(routing_config=RoutingConfig(current_deployment_version=current))
        return DescribeWorkerDeploymentResponse(worker_deployment_info=info)

    async def terminate(self, *, reason: str) -> None:
        """End the last `fact.hook` call."""

    def get_workflow_handle(self, _workflow_id: str, **_kwargs: object) -> FakeRoute:
        return self

    async def fetch_history_events(self, **_kwargs: object) -> AsyncIterator[HistoryEvent]:
        """Return the history of the last `fact.hook` call: a worker took it when `taken`."""
        yield HistoryEvent(event_type=EventType.EVENT_TYPE_WORKFLOW_EXECUTION_STARTED)
        if self.taken:
            yield HistoryEvent(event_type=EventType.EVENT_TYPE_WORKFLOW_TASK_STARTED)

    async def execute_workflow(  # noqa: PLR0913 - Temporal's own keywords
        self,
        workflow: str,
        arg: HookInput,
        *,
        id: str,  # noqa: A002
        task_queue: str,  # noqa: ARG002
        result_type: type[HookOutput],
        execution_timeout: timedelta,  # noqa: ARG002
    ) -> HookOutput:
        assert workflow == HOOK_WORKFLOW
        task = TaskInfo.model_validate_json(arg.input)
        self.routed.append(task)
        self.calls.append(id)
        answer = self.route(task)
        if isinstance(answer, BaseException):
            raise answer
        return result_type(result=json.dumps(answer), build_id=self.build_id)


def pin_of(kwargs: dict[str, Any]) -> str | None:
    """Return the build id a start was pinned to, if any."""
    override = kwargs.get("versioning_override")
    return override.version.build_id if override is not None else None
