"""`write_ci_logs` on the local runner: a failed job's whole log, into the run's workspace from disk or the store."""

# ruff: noqa: ASYNC240 - the test sets up files
import subprocess
from pathlib import Path

import httpx
import pytest
from fact.core.artifacts import step_key
from fact.core.change_set_inputs import CILogsInput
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


async def test_a_log_on_the_runners_disk_is_scrubbed_and_not_downloaded(tmp_path: Path) -> None:
    """No API to ask: any request fails the test."""

    def refuse(request: httpx.Request) -> httpx.Response:
        pytest.fail(f"asked for {request.url}")

    handle = WorkspaceHandle(run_id="run-1", root=str(tmp_path / "ws"), task_queue="q", repos={})
    (tmp_path / "ws").mkdir()
    logs = tmp_path / "step logs é"
    on_disk = logs / "run-1" / "wait_for_ci" / "1" / "job-42.log"
    on_disk.parent.mkdir(parents=True)
    secret = "a-value-only-the-runner-holds"  # noqa: S105 - a test value
    on_disk.write_text(f"{LOG}token={secret}\n", encoding="utf-8", newline="\n")
    key = step_key("run-1", "wait_for_ci", 1, "job-42.log")

    async with httpx.AsyncClient(transport=httpx.MockTransport(refuse)) as client:
        reporter = StepReporter("http://test", client, logs, held=lambda: {"TOKEN": secret})
        spec = CILogsInput(run_id="run-1", handle=handle, logs=[key])
        written = await ActivityEnvironment().run(
            CILogActivities(LocalRunner(Settings()), reporter).write_ci_logs, spec
        )

    assert Path(written[key]).read_text(encoding="utf-8") == f"{LOG}token=[scrubbed]\n"


@pytest.mark.parametrize("key", ["runs/../outside.log", "runs//outside.log", "/outside.log", "other/outside.log"])
async def test_a_key_never_names_a_file_outside_the_step_logs(tmp_path: Path, key: str) -> None:
    (tmp_path / "logs").mkdir()
    (tmp_path / "logs" / "outside.log").write_text("not a run's", encoding="utf-8")
    (tmp_path / "outside.log").write_text("not the runner's", encoding="utf-8")
    async with httpx.AsyncClient() as client:
        assert await StepReporter("http://test", client, tmp_path / "logs").local_artifact(key) is None
