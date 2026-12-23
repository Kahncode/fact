"""
The factory project's routing, which every project must have.

Every task the factory opens (an AI edit, an analysis, a gate's chat) names its workflow and never routes. The check
still routes sample tasks through this hook, so it answers AI edit's workflow for any task.
"""

from fact.sdk import TaskInfo, Workflow, route

from ..workflows.edit import Edit


@route
def route(task: TaskInfo) -> type[Workflow]:  # noqa: ARG001 - no task of the factory routes
    return Edit
