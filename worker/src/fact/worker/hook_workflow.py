"""
The `fact.hook` framework workflow: a project version's hooks, called outside a run (`fact.core.hooks`).

Every project's workflow worker (`wf-<project>`, and `wf-_factory`) serves one, made for its version
(`hook_workflow`): its input is the hook's name and input JSON, its result the hook's result JSON and the build id of
the version that answered. It calls the hook's pure function in workflow code, with no activity (`fact.sdk.hooks`);
an unknown hook, a raise or a result that is not a workflow of the version fails it at once (a non-retryable
`ApplicationError` of type `HookError`) with a message naming the cause, its one detail the version's build id.

Each version's class is set on this module under a name of its own, so the workflow sandbox, which imports a workflow
class again by its module and name, finds it: `fact` passes through the sandbox, so it is this very class.
"""

import re
import sys
from collections.abc import Callable, Collection, Mapping
from typing import Any, ClassVar

from fact.core.hooks import HOOK_WORKFLOW, HookInput, HookOutput
from fact.sdk.hooks import HookError, call_hook
from temporalio import workflow
from temporalio.exceptions import ApplicationError

HOOK_ERROR = "HookError"  # the `ApplicationError` type a hook that cannot answer fails the workflow with


class HookWorkflow:
    """The base of each version's `fact.hook` class: its hooks, its workflows' names and its build id."""

    hooks: ClassVar[Mapping[str, Callable[..., Any]]]
    workflow_names: ClassVar[frozenset[str]]
    build_id: ClassVar[str]


def hook_workflow(
    project: str, build_id: str, hooks: Mapping[str, Callable[..., Any]], workflows: Collection[str]
) -> type[HookWorkflow]:
    """Return the `fact.hook` workflow class of a project version (made once per project and build id)."""
    name = "Hook_" + re.sub(r"\W", "_", f"{project}_{build_id}")
    module = sys.modules[__name__]
    known = getattr(module, name, None)
    if isinstance(known, type) and issubclass(known, HookWorkflow):
        return known
    attributes = {"hooks": dict(hooks), "workflow_names": frozenset(workflows), "build_id": build_id}
    cls = type(name, (HookWorkflow,), {"__module__": __name__, "__qualname__": name, **attributes})

    # no annotation on `self`: Temporal would read it as the workflow's first argument
    async def run(self, spec: HookInput) -> HookOutput:  # noqa: ANN001, ARG001
        try:
            result = call_hook(cls.hooks, cls.workflow_names, spec.hook, spec.input)
        except HookError as exc:
            raise ApplicationError(str(exc), cls.build_id, type=HOOK_ERROR, non_retryable=True) from None
        return HookOutput(result=result, build_id=cls.build_id)

    run.__module__, run.__qualname__ = __name__, f"{name}.run"  # Temporal: defined on the class itself
    cls.run = workflow.run(run)  # type: ignore[attr-defined]
    workflow.defn(name=HOOK_WORKFLOW)(cls)
    setattr(module, name, cls)
    return cls
