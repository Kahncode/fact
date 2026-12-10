"""
Which workflow a task's run takes: called at every start, so each run routes again.

`task` holds the task's key, source, title, body, labels, type, complexity, priority, state, parent and what started
the run. Return one of this project's workflow classes; a raise holds the task with the error.
"""

from fact.sdk import TaskInfo, Workflow, route

from ..workflows.standard import Standard


@route
def route(task: TaskInfo) -> type[Workflow]:  # noqa: ARG001 - every task runs `standard` for now
    # A complex task could run a workflow of its own, with a stronger model:
    # if "complexity:complex" in task.labels:
    #     return Strong
    return Standard
