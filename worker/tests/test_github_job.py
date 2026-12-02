"""
A GitHub runners job: the runner workflow fact ships, what the job prints, the queue it polls and when it exits.

The job's log is public on a public repository (`docs/spec/09-runners-and-harnesses.md`, GitHub runners: Public logs).
"""

import subprocess
import sys
from collections.abc import Callable
from http import HTTPStatus
from pathlib import Path

import httpx
import pytest
import yaml
from fact.core.activity_contract import github_runner_queue
from fact.core.enums import StepKind, StepOutcome
from fact.core.github.actions import run_name
from fact.core.logging import get_logger
from fact.core.pools import RunnerPoolSettings
from fact.core.settings import Settings
from fact.core.version import VERSION
from fact.worker.github_job import RunWatch
from fact.worker.github_job_role import job_workers, serve_until_ended
from fact.worker.job_output import job_output
from fact.worker.loader import ProjectWorkflows
from fact.worker.reporting import StepReporter
from temporal_env import time_skipping_env

TEMPLATE = Path(__file__).parents[1] / "src" / "fact" / "worker" / "templates" / "fact-runner.yaml"
TOKEN = "ghs_" + "a1B2c3D4" * 5  # a GitHub installation token's shape  # pragma: allowlist secret
RUN = "run-7"


def test_the_runner_workflow_lints_asks_for_no_secret_and_only_its_two_permissions() -> None:
    actionlint = Path(sys.executable).parent / ("actionlint.exe" if sys.platform == "win32" else "actionlint")
    linted = subprocess.run(  # noqa: S603 - the dev dependency's binary, fixed arguments
        [str(actionlint), "-no-color", str(TEMPLATE)], capture_output=True, text=True, timeout=30, check=False
    )
    assert linted.returncode == 0, linted.stdout + linted.stderr
    text = TEMPLATE.read_text(encoding="utf-8")
    workflow = yaml.safe_load(text)
    assert "secrets." not in text
    assert workflow["permissions"] == {"id-token": "write", "contents": "read"}
    assert all("permissions" not in job for job in workflow["jobs"].values())
    # the dispatch passes these three inputs and finds the Actions run by this name (`dispatch_github_runner`)
    assert set(workflow[True]["workflow_dispatch"]["inputs"]) == {"run_id", "factory_sha", "home_sha"}
    assert workflow["run-name"] == run_name("${{ inputs.run_id }}")


async def test_in_job_mode_command_output_and_a_logged_token_reach_only_the_jobs_log_file(
    tmp_path: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    async with httpx.AsyncClient(transport=httpx.MockTransport(lambda _: httpx.Response(404))) as http:
        reporter = StepReporter("http://api", http, log_dir=tmp_path / "steps")
        job_log = tmp_path / "job.log"
        with job_output(job_log, "production"):
            get_logger("test").info("github_job_started", run_id=RUN, token=TOKEN)
            async with reporter.step(RUN, "implement", StepKind.SHELL, 1) as step:
                command = f"print('compiled {TOKEN}'); import sys; print('warning {TOKEN}', file=sys.stderr)"
                subprocess.run([sys.executable, "-c", command], check=True, timeout=30)  # noqa: S603, ASYNC221
                step.log(f"step output {TOKEN}")
                step.finish(StepOutcome.PASSED, "done")
            print(f"a stray print {TOKEN}")  # noqa: T201
    out, err = capfd.readouterr()
    assert TOKEN not in out + err
    assert out.splitlines() == [
        f"fact: github_job_started run_id={RUN}",
        "fact: step_started stage_id=implement attempt=1",
        "fact: step_finished stage_id=implement outcome=passed",
    ]
    kept = job_log.read_text(encoding="utf-8")
    assert all(line in kept for line in (f"compiled {TOKEN}", f"warning {TOKEN}", f"a stray print {TOKEN}"))


def _statuses(answers: list[httpx.Response], seen: list[str]) -> Callable[[httpx.Request], httpx.Response]:
    def answer(request: httpx.Request) -> httpx.Response:
        seen.append(request.url.path)
        return answers.pop(0)

    return answer


async def _no_wait(_: float) -> None:
    return None


@pytest.mark.parametrize(
    ("last", "ended"),
    [
        (httpx.Response(200, json={"run_id": RUN, "status": "finished"}), "finished"),
        (httpx.Response(HTTPStatus.UNAUTHORIZED), "401"),  # an ended run's token is no credential
    ],
)
async def test_the_job_polls_only_its_runs_queue_and_exits_once_the_run_ends(
    settings: Settings, tmp_path: Path, last: httpx.Response, ended: str
) -> None:
    env = await time_skipping_env()
    pool = RunnerPoolSettings(name="actions", kind="github")
    project = ProjectWorkflows("acme", "acme/home", "b" * 40, tmp_path, VERSION, (), pool=pool)
    running = httpx.Response(200, json={"run_id": RUN, "status": "running"})
    seen: list[str] = []
    transport = httpx.MockTransport(_statuses([running, running, last], seen))
    async with httpx.AsyncClient(transport=transport) as http:
        workers = job_workers(env.client, settings, http, project, RUN, None)
        assert {w.task_queue for w in workers} == {github_runner_queue(RUN)}
        watch = RunWatch(http, "http://api", RUN, sleep=_no_wait)

        assert await serve_until_ended(workers, watch) == ended

    assert seen == [f"/api/v1/runner/runs/{RUN}/status"] * 3
