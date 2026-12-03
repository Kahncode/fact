"""
`save_session` and `restore_session` on the local runner: a session's files over a long wait.

The files a harness's result named go to the artifact store and come back at the same paths in a fresh workspace,
where the session resumes.
"""

# ruff: noqa: F811, ASYNC240 - fixtures imported from agent_env by name; the test sets up files
import shutil
from pathlib import Path

import httpx
from agent_env import (
    Env,
    FakeHarness,
    env,  # noqa: F401 - fixture
    handle,  # noqa: F401 - fixture
    result,
)
from fact.core.activity_contract import SessionFileInput
from fact.core.artifacts import session_key
from fact.core.enums import StepOutcome
from fact.core.types import WorkspaceHandle
from fact.worker.activities.sessions import SessionActivities, unbundle
from fact.worker.reporting import StepReporter
from temporalio.testing import ActivityEnvironment

SESSION = "s-1"
TRANSCRIPT = '{"type":"user","session_id":"s-1"}\n{"type":"assistant"}\n'


def _spec(handle: WorkspaceHandle, session: str = SESSION) -> SessionFileInput:
    key = session_key(handle.run_id, session)
    return SessionFileInput(run_id=handle.run_id, handle=handle, stage_id="implement", session_id=session, key=key)


async def test_a_session_saved_during_a_long_wait_resumes_in_a_fresh_workspace(
    env: Env, client: httpx.AsyncClient, tmp_path: Path
) -> None:
    session_file = tmp_path / "agent-config" / "projects" / "ws" / f"{SESSION}.jsonl"  # outside the workspace
    named = result(session_files=[str(session_file)])
    harness = FakeHarness(named, session_files={str(session_file): TRANSCRIPT}, resume_check=True)
    sessions = SessionActivities(env.runner, StepReporter("http://test", client))
    assert (await env.run(harness)).outcome == StepOutcome.PASSED

    assert await ActivityEnvironment().run(sessions.save_session, _spec(env.handle))
    stored = await client.get(f"/api/v1/artifacts/{session_key(env.handle.run_id, SESSION)}")
    assert unbundle(stored.content) == {str(session_file): TRANSCRIPT.encode()}
    shutil.rmtree(env.handle.root)  # the long wait tears the workspace down; the session's file goes with its machine
    session_file.unlink()  # the fake resumes only when the file is back where the result named it
    Path(env.handle.repos["acme/widget"], ".fact", "prompts").mkdir(parents=True)  # the fresh workspace's clone
    Path(env.handle.repos["acme/widget"], ".fact", "prompts", "implement.md").write_text("go", encoding="utf-8")

    await ActivityEnvironment().run(sessions.restore_session, _spec(env.handle))
    assert session_file.read_text(encoding="utf-8") == TRANSCRIPT
    resumed = await env.run(harness, attempt=2, resume_session_id=SESSION, context="answered")

    assert resumed.outcome == StepOutcome.PASSED, resumed.summary
    assert harness.requests[-1].resume_session_id == SESSION


async def test_a_session_the_workspace_never_ran_has_nothing_to_save(env: Env, client: httpx.AsyncClient) -> None:
    Path(env.handle.root).mkdir(parents=True, exist_ok=True)
    sessions = SessionActivities(env.runner, StepReporter("http://test", client))
    assert not await ActivityEnvironment().run(sessions.save_session, _spec(env.handle, "never-ran"))
