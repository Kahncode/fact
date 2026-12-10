"""
Project hooks in the SDK: the decorators a project marks its hook functions with, and calling one.

A hook is a pure function in `.fact/hooks/<hook>.py` (`fact.core.hooks`). The first is `route`, which picks the
workflow a task's run takes:

```python
from fact.sdk import TaskInfo, Workflow, route

from ..workflows.standard import Standard  # the project's own workflows


@route
def route(task: TaskInfo) -> type[Workflow]:
    return Standard
```

`call_hook` runs one for the `fact.hook` workflow (`fact.worker.hook_workflow`) and `fact.sdk.check` (over sample
tasks): an unknown hook, a raise, or a result that is not a workflow of the version is a `HookError` naming the cause.
"""

import inspect
import json
from collections.abc import Callable, Collection, Mapping
from types import ModuleType
from typing import Any

from fact.core.hooks import HOOKS, ROUTE, TaskInfo
from fact.sdk.base import FactWorkflow
from pydantic import ValidationError

HOOK_ATTRIBUTE = "__fact_hook__"  # set on a hook function by its decorator: the hook's name
_DEFINITION = "__temporal_workflow_definition"

type Hook = Callable[..., Any]
type Route = Callable[[TaskInfo], type[FactWorkflow]]


class HookError(Exception):
    """A hook could not answer: unknown, invalid input, it raised, or its result is not what the hook returns."""


def route(fn: Route) -> Route:
    """Mark `fn` as the project's `route` hook: given a task, the workflow class its run takes."""
    setattr(fn, HOOK_ATTRIBUTE, ROUTE)
    return fn


def hook_name(obj: object) -> str | None:
    """Return the hook `obj` was marked as by its decorator, or None."""
    name = getattr(obj, HOOK_ATTRIBUTE, None) if inspect.isfunction(obj) else None
    return name if isinstance(name, str) else None


def hooks_in(module: ModuleType) -> list[tuple[str, Hook]]:
    """Return the hook functions defined in `module` itself, each with its hook's name, in definition order."""
    return [
        (name, fn)
        for fn in vars(module).values()
        if (name := hook_name(fn)) is not None and getattr(fn, "__module__", None) == module.__name__
    ]


def workflow_name_of(obj: object) -> str | None:
    """Return the registered name of a workflow class (`@workflow(name)`), or None when `obj` is not one."""
    if not (isinstance(obj, type) and issubclass(obj, FactWorkflow)) or _DEFINITION not in vars(obj):
        return None
    return getattr(obj, _DEFINITION).name


def route_answer(fn: Hook, task: TaskInfo, workflows: Collection[str]) -> str:
    """Call a `route` hook for `task`; the workflow's registered name, or a `HookError` naming why there is none."""
    try:
        chosen = fn(task)
    except Exception as exc:
        msg = f"route raised {type(exc).__name__}: {exc} (task {task.key})"
        raise HookError(msg) from exc
    name = workflow_name_of(chosen)
    if name is None or name not in workflows:
        msg = f"route returned {chosen!r} for task {task.key}, which is not a workflow of this version"
        if name is not None:
            msg += f" (workflow {name!r} is not among {sorted(workflows)})"
        raise HookError(msg)
    return name


def call_hook(hooks: Mapping[str, Hook], workflows: Collection[str], hook: str, input_json: str) -> str:
    """
    Run the version's hook `hook` on its input (JSON) and return its result as JSON.

    `hooks` maps each hook the version defines to its function, `workflows` holds the version's workflow names.
    """
    fn = hooks.get(hook)
    if fn is None:
        known = f"one of {list(HOOKS)}" if hook not in HOOKS else "none in .fact/hooks/"
        msg = f"this version has no {hook!r} hook ({known})"
        raise HookError(msg)
    if hook == ROUTE:
        try:
            task = TaskInfo.model_validate_json(input_json)
        except ValidationError as exc:
            msg = f"invalid input for the route hook: {exc}"
            raise HookError(msg) from exc
        return json.dumps(route_answer(fn, task, workflows))
    msg = f"fact cannot call the {hook!r} hook"  # a hook named in `HOOKS` this function does not call yet
    raise HookError(msg)
