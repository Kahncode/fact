"""`fact.hook` runs a version's `route` hook in the workflow sandbox and answers with the version's build id."""

import json
import uuid
from pathlib import Path

import pytest
from fact.core.hooks import HOOK_WORKFLOW, HookInput, HookOutput, TaskInfo
from fact.worker.hook_workflow import HOOK_ERROR, hook_workflow
from fact.worker.loader import sandbox_runner
from fact.worker.workflow_imports import load_hooks, load_workflows
from temporal_env import time_skipping_env
from temporalio.client import WorkflowFailureError
from temporalio.exceptions import ApplicationError
from temporalio.worker import Worker

WORKFLOWS = """
from fact.sdk import Workflow, workflow


@workflow("standard")
class Standard(Workflow):
    async def steps(self) -> None:
        return None


@workflow("strong")
class Strong(Workflow):
    async def steps(self) -> None:
        return None


class NotRegistered(Workflow):
    async def steps(self) -> None:
        return None
"""

ROUTE = """
from fact.sdk import TaskInfo, Workflow, route

from ..workflows.standard import NotRegistered, Standard, Strong


@route
def route(task: TaskInfo) -> type[Workflow]:
    if task.title == "boom":
        raise RuntimeError("cannot route this one")
    if task.title == "elsewhere":
        return NotRegistered
    return Strong if "complexity:complex" in task.labels else Standard
"""


@pytest.fixture
def hook_class(tmp_path: Path) -> tuple[type, str, str]:
    """Return the `fact.hook` workflow class of a fresh version, its queue and its build id."""
    project, sha = f"hooks-{uuid.uuid4().hex[:8]}", uuid.uuid4().hex * 2
    fact_dir = tmp_path / ".fact"
    (fact_dir / "workflows").mkdir(parents=True)
    (fact_dir / "hooks").mkdir()
    (fact_dir / "workflows" / "standard.py").write_text(WORKFLOWS, encoding="utf-8")
    (fact_dir / "hooks" / "route.py").write_text(ROUTE, encoding="utf-8")
    workflows = load_workflows(project, tmp_path, sha)
    hooks, problems = load_hooks(project, tmp_path, sha, workflows)  # as the worker loads a version, checked
    assert problems == []
    build_id = f"{sha[:12]}+{uuid.uuid4().hex}"
    return hook_workflow(project, build_id, hooks, ["standard", "strong"]), f"wf-{project}", build_id


async def _run(hook_class: tuple[type, str, str], hook: str, input_json: str) -> HookOutput:
    cls, queue, _ = hook_class
    env = await time_skipping_env()
    async with Worker(env.client, task_queue=queue, workflows=[cls], workflow_runner=sandbox_runner()):
        return await env.client.execute_workflow(
            HOOK_WORKFLOW,
            HookInput(hook=hook, input=input_json),
            id=f"hook-{uuid.uuid4().hex[:8]}",
            task_queue=queue,
            result_type=HookOutput,
        )


def _task(title: str = "Fix it", labels: tuple[str, ...] = ()) -> str:
    return TaskInfo(key="gh:acme/app#7", source="github", title=title, labels=labels).model_dump_json()


async def test_route_answers_the_workflow_name_and_the_build_id(hook_class: tuple[type, str, str]) -> None:
    output = await _run(hook_class, "route", _task(labels=("complexity:complex",)))

    assert output == HookOutput(result=json.dumps("strong"), build_id=hook_class[2])


@pytest.mark.parametrize(
    ("hook", "input_json", "cause"),
    [
        ("triage", _task(), "this version has no 'triage' hook"),
        ("route", _task("boom"), "route raised RuntimeError: cannot route this one (task gh:acme/app#7)"),
        ("route", _task("elsewhere"), "which is not a workflow of this version"),
    ],
)
async def test_a_hook_that_cannot_answer_fails_naming_the_cause(
    hook_class: tuple[type, str, str], hook: str, input_json: str, cause: str
) -> None:
    with pytest.raises(WorkflowFailureError) as raised:
        await _run(hook_class, hook, input_json)

    failure = raised.value.cause
    assert isinstance(failure, ApplicationError)
    assert failure.type == HOOK_ERROR
    assert cause in failure.message
    assert failure.details == (hook_class[2],)  # the build id of the version that answered
