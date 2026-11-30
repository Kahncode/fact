"""`save_session` and `restore_session` on the local runner: a session's file to the artifact store and back."""

from pathlib import Path

import httpx
import pytest
from fact.core.activity_contract import SessionFileInput
from fact.core.artifacts import session_key
from fact.core.settings import Settings
from fact.core.types import WorkspaceHandle
from fact.worker.activities.sessions import SessionActivities
from fact.worker.harnesses import ClaudeCodeHarness
from fact.worker.harnesses.claude_code_sessions import project_folder
from fact.worker.reporting import StepReporter
from fact.worker.runners import LocalRunner
from temporalio.testing import ActivityEnvironment

SESSION = "80ea6d1c-fe93-46a2-866a-e0872757af8d"
TRANSCRIPT = b'{"type":"user","session_id":"80ea6d1c"}\n{"type":"assistant"}\n'


@pytest.fixture
def config(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Point `CLAUDE_CONFIG_DIR`, the local Claude Code config dir, at a temporary folder."""
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "claude"))
    return tmp_path / "claude"


def _spec(handle: WorkspaceHandle, session: str = SESSION) -> SessionFileInput:
    key = session_key(handle.run_id, session)
    return SessionFileInput(run_id=handle.run_id, handle=handle, stage_id="implement", session_id=session, key=key)


async def test_a_saved_session_comes_back_where_resume_looks_for_it(
    settings: Settings, client: httpx.AsyncClient, run_id: str, config: Path
) -> None:
    runner = LocalRunner(settings)
    sessions = SessionActivities({"claude-code": ClaudeCodeHarness(runner)}, StepReporter("http://test", client))
    root = settings.workspaces_dir / run_id
    root.mkdir(parents=True)
    handle = WorkspaceHandle(run_id=run_id, root=str(root), task_queue=runner.task_queue, repos={}, branches={})
    saved_at = config / "projects" / project_folder(str(root.resolve())) / f"{SESSION}.jsonl"
    saved_at.parent.mkdir(parents=True)
    saved_at.write_bytes(TRANSCRIPT)

    assert await ActivityEnvironment().run(sessions.save_session, _spec(handle))
    stored = await client.get(f"/api/v1/artifacts/{session_key(run_id, SESSION)}")
    assert stored.content == TRANSCRIPT
    saved_at.unlink()  # the session is gone with its workspace (another machine's, or a container's volume)
    await ActivityEnvironment().run(sessions.restore_session, _spec(handle))

    assert saved_at.read_bytes() == TRANSCRIPT
    assert not await ActivityEnvironment().run(sessions.save_session, _spec(handle, "never-ran"))  # nothing to keep
