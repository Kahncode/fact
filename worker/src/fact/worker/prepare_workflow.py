"""
The `fact.prepare_session` framework workflow: a chat's session prepared while the person types.

Every project's workflow worker (`wf-<project>`, and `builtin-<project>`) serves one, made for its version
(`prepare_workflow`), as it serves `fact.hook`: it knows the version's workflow classes, so it prepares what the chat's
run would (`fact.core.prepared_sessions`). Given the input of the run the first message would start, under its reserved
id, it prepares that run's workspace on a runner of its pool (`prepare_chat`, on the pool's past-cap queue: no slot),
restores a draft's saved agent session and starts the chat step's agent (`prepare_agent`), then sleeps `PREPARED_TTL`
plus `DISCARD_MARGIN` and removes it unless the first message's run holds it (`discard_prepared`). A step that fails
prepares less and fails nothing: the run prepares what it does not find, as without it. A workflow that is no chat (no
`Interactive` step, no shared light sandbox) prepares nothing.

Each version's class is set on this module under a name of its own, so the workflow sandbox, which imports a workflow
class again by its module and name, finds it.
"""

import re
import sys
from collections.abc import Mapping
from typing import Any, ClassVar

from fact.core.activity_contract import CAN_USE_HARNESS, DISCARD_PREPARED, PREPARE_AGENT, PREPARE_CHAT, RESTORE_SESSION
from fact.core.artifacts import session_key
from fact.core.harness_spec import Harness
from fact.core.prepared_sessions import DISCARD_MARGIN, PREPARE_WORKFLOW, PREPARED_STAGE, PREPARED_TTL, PrepareInput
from fact.core.sandboxes import STOCK_SANDBOX
from fact.core.session_inputs import SessionFileInput
from fact.core.step_inputs import AgentStepInput, CanUseHarnessInput
from fact.core.types import RunInput, WorkspaceHandle, WorkspaceSpec
from fact.sdk.activities import call_activity
from fact.sdk.base import FactWorkflow
from fact.sdk.interactive_choices import opening_choice
from fact.sdk.interactive_session import Interactive
from fact.sdk.run_machine import FirstUsable
from fact.sdk.run_workspace import is_chat
from fact.sdk.stages import declarations
from fact.sdk.step_defaults import HARNESS, resolve
from temporalio import workflow
from temporalio.exceptions import ActivityError


def chat_step(cls: type[FactWorkflow]) -> Interactive[Any] | None:
    """Return the workflow's chat: its first `Interactive` step, in a light workspace (`fact.sdk.run_workspace.is_chat`)."""
    if not is_chat(cls):
        return None
    return next((s for s in declarations(cls) if isinstance(s, Interactive)), None)


def workspace_spec(cls: type[FactWorkflow], run: RunInput) -> WorkspaceSpec | None:
    """Return the workspace the chat's run prepares (`fact.sdk.run_workspace`); None unless a shared sandbox's folder."""
    if run.dry:
        return None
    return WorkspaceSpec(
        run_id=run.run_id,
        task_key=run.task.key,
        repos=run.repos,
        sandbox=cls.sandbox or STOCK_SANDBOX,
        sandbox_args=list(cls.sandbox_args),
        light=True,
        chat=True,
    )


async def turn_harness(
    cls: type[FactWorkflow], step: Interactive[Any], run: RunInput, handle: WorkspaceHandle
) -> Harness:
    """Return the harness of the chat's first turn (`fact.sdk.interactive_harness`), asking the machine for a list's."""
    picked = opening_choice(step, run)
    declared = step.choices.get(picked or "", step.harness) or cls.harness or HARNESS
    if isinstance(declared, Harness):
        return declared
    if not isinstance(declared, FirstUsable):  # `fact.sdk.check` refuses any other chooser for an `Interactive` step
        msg = f"{step.id} needs a harness value or `first_usable([...])`: the turns resume one session"
        raise TypeError(msg)
    saved = run.resumed_session.harness if run.resumed_session is not None else None
    listed = sorted(declared.harnesses, key=lambda each: each.name != saved)  # a draft's own first
    for harness in listed:
        spec = CanUseHarnessInput(run_id=run.run_id, handle=handle, harness=harness)
        if await call_activity(CAN_USE_HARNESS, spec, bool, handle=handle):
            return harness
    return declared.harnesses[0]


def agent_input(
    step: Interactive[Any], run: RunInput, handle: WorkspaceHandle, harness: Harness, resume: str | None
) -> AgentStepInput:
    """Return the agent step input of the chat's first turn, as far as its launch goes (`fact.sdk.agents`)."""
    limits = resolve(run.step_defaults).agent
    return AgentStepInput(
        run_id=run.run_id,
        stage_id=f"{PREPARED_STAGE}-{step.id}",
        attempt=1,
        handle=handle,
        task=run.task,
        prompt_name=step.prompt,
        harness=harness,
        max_turns=limits.max_turns,
        permission_mode=limits.permission_mode,
        home_repo=run.home_repo,
        resume_session_id=resume,
        factory_prompts=run.built_in,
        keep_alive_s=(PREPARED_TTL + DISCARD_MARGIN).total_seconds(),
    )


class PrepareWorkflow:
    """The base of each version's `fact.prepare_session` class: its workflows, by registered name."""

    workflows: ClassVar[Mapping[str, type[FactWorkflow]]]


async def _restore(step: Interactive[Any], run: RunInput, handle: WorkspaceHandle, harness: Harness) -> str | None:
    """Put a draft's saved session back in the workspace; its id, or None: none, another harness's, or it failed."""
    saved = run.resumed_session
    if saved is None or saved.stage_id != step.id or saved.harness not in {None, harness.name}:
        return None
    spec = SessionFileInput(
        run_id=run.run_id,
        handle=handle,
        stage_id=step.id,
        session_id=saved.session_id,
        key=session_key(saved.run_id, saved.session_id),
        fallback=True,
    )
    try:
        await call_activity(RESTORE_SESSION, spec, type(None), handle=handle)
    except ActivityError as exc:
        workflow.logger.warning("restoring session %s failed: %s", saved.session_id, exc.cause or exc)
        return None
    return saved.session_id


async def prepare(cls: type[FactWorkflow], run: RunInput) -> bool:
    """Prepare the chat's session, wait for its first message, remove it unless taken; whether it prepared one."""
    step, spec = chat_step(cls), workspace_spec(cls, run)
    if step is None or spec is None:
        return False
    try:
        handle = await call_activity(PREPARE_CHAT, spec, WorkspaceHandle, handle=None, pool=run.runner_pool)
    except ActivityError as exc:
        workflow.logger.warning("preparing %s failed: %s", run.run_id, exc.cause or exc)
        return False
    try:
        harness = await turn_harness(cls, step, run, handle)
        resume = await _restore(step, run, handle, harness)
        await call_activity(PREPARE_AGENT, agent_input(step, run, handle, harness, resume), bool, handle=handle)
    except ActivityError as exc:  # its workspace stays prepared: the first turn starts the agent itself
        workflow.logger.warning("starting %s's agent failed: %s", run.run_id, exc.cause or exc)
    await workflow.sleep(PREPARED_TTL + DISCARD_MARGIN)
    await call_activity(DISCARD_PREPARED, handle, bool, handle=handle)
    return True


def prepare_workflow(project: str, build_id: str, workflows: Mapping[str, type[FactWorkflow]]) -> type[PrepareWorkflow]:
    """Return the `fact.prepare_session` workflow class of a project version (made once per project and build id)."""
    name = "Prepare_" + re.sub(r"\W", "_", f"{project}_{build_id}")
    module = sys.modules[__name__]
    known = getattr(module, name, None)
    if isinstance(known, type) and issubclass(known, PrepareWorkflow):
        return known
    cls = type(name, (PrepareWorkflow,), {"__module__": __name__, "__qualname__": name, "workflows": dict(workflows)})

    # no annotation on `self`: Temporal would read it as the workflow's first argument
    async def run(self, spec: PrepareInput) -> bool:  # noqa: ANN001, ARG001
        chat = cls.workflows.get(spec.workflow)
        return chat is not None and await prepare(chat, spec.run)

    run.__module__, run.__qualname__ = __name__, f"{name}.run"  # Temporal: defined on the class itself
    cls.run = workflow.run(run)  # ty: ignore[missing-attribute] - `PrepareWorkflow` declares no `run`: this adds it
    workflow.defn(name=PREPARE_WORKFLOW)(cls)
    setattr(module, name, cls)
    return cls
