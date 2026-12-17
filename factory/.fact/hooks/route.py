"""
The factory project's routing, which every project must have: a task of work type `onboard` runs `onboard`.

The tasks the factory opens today (a new project's setup, an AI edit, an analysis, a gate's chat) name their workflow and
never route; any other task is no work of the factory's.
"""

from fact.sdk import TaskInfo, Workflow, route

from ..workflows.onboard import Onboard


@route
def route(task: TaskInfo) -> type[Workflow]:
    if task.type == "onboard":
        return Onboard
    msg = f"the factory runs only onboarding tasks, not {task.key} (type {task.type})"
    raise ValueError(msg)
