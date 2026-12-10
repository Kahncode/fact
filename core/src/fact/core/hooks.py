"""
Project hooks: project code the factory calls outside a run (`docs/spec/09-runners-and-harnesses.md`, Project hooks).

Each hook is a pure function in a project's `.fact/hooks/<hook>.py`, marked with its `fact.sdk` decorator. The API
calls one by running the framework workflow `fact.hook` (`HOOK_WORKFLOW`) on the project's workflow queue with a
`HookInput` (the hook's name and its input as JSON) and gets a `HookOutput` back: the hook's result as JSON and the
build id of the version that answered. The first hook is `route` (`ROUTE`): given a `TaskInfo`, it names the workflow
the task's run takes (its result is that workflow's registered name).
"""

from typing import Literal

from fact.core.types import Complexity, Priority, TaskType
from pydantic import BaseModel, ConfigDict, Field

HOOK_WORKFLOW = "fact.hook"  # the framework workflow every project's workflow worker serves
ROUTE = "route"
HOOKS: tuple[str, ...] = (ROUTE,)  # every hook a project may define, one file each: `.fact/hooks/<hook>.py`

TaskSourceName = Literal["github", "internal"]
# what started the run being routed: the scheduler, a person's Run now, a planning start, a restart (lost, upgrade)
RouteTrigger = Literal["scheduler", "manual", "plan", "restart"]
# the task's state as the Tasks page shows it (`fact.core.tasks.views.TaskState`)
TaskInfoState = Literal["needs_human", "running", "idea", "ready", "blocked", "planned", "closed"]


class TaskInfo(BaseModel):
    """What a project hook knows of a task: the `route` hook's input."""

    model_config = ConfigDict(frozen=True)

    key: str  # such as "gh:owner/repo#12" or "fact:<project>/<name>"
    source: TaskSourceName
    title: str
    body: str = ""  # trusted: every start but a planning session's checks the issue's trust first
    labels: tuple[str, ...] = ()  # every label the task carries, `fact:*` ones too
    type: TaskType = "feature"
    complexity: Complexity = "standard"
    priority: Priority = "medium"
    state: TaskInfoState = "ready"
    parent: str | None = None  # the parent task's key
    trigger: RouteTrigger = "scheduler"


class HookInput(BaseModel):
    """The `fact.hook` workflow's input: which hook, and its input as JSON (a `TaskInfo` for `route`)."""

    model_config = ConfigDict(frozen=True)

    hook: str
    input: str = Field(description="the hook's input, as JSON")


class HookOutput(BaseModel):
    """The `fact.hook` workflow's result: the hook's result as JSON and the build id of the version that answered."""

    model_config = ConfigDict(frozen=True)

    result: str = Field(description="the hook's result, as JSON (for `route`, the workflow's registered name)")
    build_id: str
