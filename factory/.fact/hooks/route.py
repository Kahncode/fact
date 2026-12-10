"""
The factory project's routing: an onboarding task runs `onboard`.

AI edit's runs name their workflow (`edit`) and never route; any other task is no work of the factory's.
"""

from fact.sdk import TaskInfo, Workflow, route

from ..workflows.onboard import Onboard


@route
def route(task: TaskInfo) -> type[Workflow]:
    if task.type == "onboard":
        return Onboard
    msg = f"the factory runs only onboarding tasks, not {task.key} (type {task.type})"
    raise ValueError(msg)
