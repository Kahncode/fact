"""fact's own routing: every task runs `standard` (`docs/spec/09-runners-and-harnesses.md`, The `route` hook)."""

from fact.sdk import TaskInfo, Workflow, route

from ..workflows.standard import Standard


@route
def route(task: TaskInfo) -> type[Workflow]:  # noqa: ARG001 - every task runs `standard`
    return Standard
