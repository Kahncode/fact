"""`write_ci_logs` on the local runner: a failed job's whole log, from the artifact store into the run's workspace."""

# ruff: noqa: ASYNC240 - the test sets up files
import subprocess
from pathlib import Path

import httpx
from fact.core.activity_contract import CILogsInput
from fact.core.artifacts import step_key
from fact.core.settings import Settings
from fact.core.types import WorkspaceHandle
from fact.worker.activities.ci_logs import CILogActivities
from fact.worker.reporting import StepReporter
from fact.worker.runners.local import LocalRunner
from temporalio.testing import ActivityEnvironment


def _git(*args: str, cwd: Path) -> str:
    result = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=True)  # noqa: S603, S607
    return result.stdout


LOG = "##[group]Run uv run pytest\nFAILED tests/test_a.py::test_b - assert 1 == 2\n" + "teardown\n" * 1000


async def test_the_whole_log_is_in_the_workspace_outside_every_clone(
    client: httpx.AsyncClient, run_id: str, tmp_path: Path
) -> None:
    clone = tmp_path / "ws" / "widget"
    clone.mkdir(parents=True)
    _git("init", "-q", cwd=clone)
    handle = WorkspaceHandle(run_id=run_id, root=str(tmp_path / "ws"), task_queue="q", repos={"acme/w": str(clone)})
    reporter = StepReporter("http://test", client)
    stored, gone = step_key(run_id, "wait_for_ci", 1, "job-42.log"), step_key(run_id, "wait_for_ci", 1, "job-7.log")
    (tmp_path / "job-42.log").write_text(LOG, encoding="utf-8")
    assert await reporter.upload(stored, tmp_path / "job-42.log")
    activities = CILogActivities(LocalRunner(Settings()), reporter)

    spec = CILogsInput(run_id=run_id, handle=handle, logs=[stored, gone])
    written = await ActivityEnvironment().run(activities.write_ci_logs, spec)

    assert list(written) == [stored]  # a log the store no longer has is left out
    assert Path(written[stored]).read_text(encoding="utf-8") == LOG
    assert Path(written[stored]).parent == (tmp_path / "ws" / ".fact-ci").resolve()
    assert _git("status", "--porcelain", "--ignored", cwd=clone) == ""
