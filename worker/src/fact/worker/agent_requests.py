"""
The harness request of an agent step (`fact.core.harness_protocol.HarnessRequest`), from its input.

One builder for a turn (`fact.worker.activities.agent`) and for a chat's agent started ahead of its first turn
(`fact.worker.activities.prepared`): both must start the agent the same way, for the turn to take the prepared one.
"""

from pathlib import PurePosixPath

from fact.core.attached_files import CHAT_FOLDERS
from fact.core.harness_protocol import HarnessRequest
from fact.core.step_inputs import AgentStepInput
from fact.worker.runners import Runner
from fact.worker.step_protocol import root_path


def session_folder(spec: AgentStepInput) -> str | None:
    """
    Return the folder the agent starts in, relative to the workspace root: the clone of its one repository.

    The agent then loads that repository's own setup (`AGENTS.md`, its settings, skills and subagents). None, the
    workspace root, for a workspace of several repositories and for fact's built-in workflows' runs
    (`factory_prompts`: onboarding, AI edit, analysis), and for a clone that is not under the root.
    """
    repos = spec.handle.repos
    if spec.factory_prompts or len(repos) != 1:
        return None
    (clone,) = repos.values()
    root = PurePosixPath(spec.handle.root.replace("\\", "/"))
    path = PurePosixPath(clone.replace("\\", "/"))
    if not path.is_relative_to(root) or path == root:
        return None
    return path.relative_to(root).as_posix()


def harness_request(  # noqa: PLR0913 - the request's parts
    spec: AgentStepInput,
    runner: Runner,
    *,
    prompt: str = "",
    schema: dict | None = None,
    instructions: str | None = None,
    prepare: bool = False,
) -> HarnessRequest:
    """Return the request of the step's session: its prompt, answer schema and instructions as rendered."""
    isolation = "none" if runner.capabilities().isolation == "none" else "container"
    return HarnessRequest(
        prompt=prompt,
        answer_schema=schema,
        model=spec.harness.model,
        tools=list(spec.harness.tools),
        arguments=list(spec.harness.arguments),
        max_turns=spec.max_turns,
        resume_session_id=spec.resume_session_id,
        permission_mode=spec.permission_mode,
        isolation=isolation,
        keep_alive_s=spec.keep_alive_s,
        working_directory=session_folder(spec),
        instructions=instructions,
        prepare=prepare,
        writable_folders=[root_path(runner, spec.handle, each) for each in CHAT_FOLDERS] if spec.chats else [],
    )
