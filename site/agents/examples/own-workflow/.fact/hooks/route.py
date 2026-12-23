"""Which workflow a task's run takes: trivial tasks run `quick`, every other the stock `standard`."""

from fact.sdk import TaskInfo, Workflow, route

from ..workflows.quick import Quick
from ..workflows.standard import Standard


@route
def route(task: TaskInfo) -> type[Workflow]:
    return Quick if task.complexity == "trivial" else Standard
