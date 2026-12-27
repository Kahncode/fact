"""
A GitHub runners job: the runner workflow fact ships, what the job prints, the queue it polls and when it exits.

The job's log is public on a public repository (`docs/spec/github-runners.md`, GitHub runners: Public logs).
"""

import gzip
import json
import os
import subprocess
import sys
from collections.abc import Callable
from datetime import UTC, datetime
from http import HTTPStatus
from pathlib import Path

import httpx
import pytest
import yaml
from fact.core.activity_contract import github_runner_queue
from fact.core.enums import StepExecutor, StepOutcome
from fact.core.github.actions import run_name
from fact.core.logging import get_logger
from fact.core.pools import RunnerPoolSettings, keyed
from fact.core.settings import Settings
from fact.core.version import VERSION
from fact.worker import github_job_role
from fact.worker.github_job import JobCredentials, RunWatch
from fact.worker.github_job_role import (
    GitHubJobOptions,
    JobRefusedError,
    job_workers,
    load_version,
    run_github_job,
    serve_until_ended,
)
from fact.worker.job_output import job_output, public_line
from fact.worker.loader import ProjectWorkflows
from fact.worker.reporting import StepReporter
from fact.worker.secrets import JOB_SECRETS_VAR
from fact.worker.temporal_jwt import IssuedJwt
from home_repo import HELLO, HomeRepo, _git, _project
from temporal_env import time_skipping_env

TEMPLATE = Path(__file__).parents[1] / "src" / "fact" / "worker" / "templates" / "fact-runner.yaml"
TOKEN = "ghs_" + "a1B2c3D4" * 5  # a GitHub installation token's shape
RUN = "run-7"


def test_the_runner_workflow_lints_passes_the_secrets_whole_to_the_run_alone_and_has_only_its_two_permissions() -> None:
    actionlint = Path(sys.executable).parent / ("actionlint.exe" if sys.platform == "win32" else "actionlint")
    linted = subprocess.run(  # noqa: S603 - the dev dependency's binary, fixed arguments
        [str(actionlint), "-no-color", str(TEMPLATE)], capture_output=True, text=True, timeout=30, check=False
    )
    assert linted.returncode == 0, linted.stdout + linted.stderr
    text = TEMPLATE.read_text(encoding="utf-8")
    workflow = yaml.safe_load(text)
    assert "secrets." not in text  # no secret by name: the project's harnesses name theirs
    (run,) = [step for step in workflow["jobs"]["run"]["steps"] if step["name"] == "Run the run"]
    assert run["env"][JOB_SECRETS_VAR] == "${{ toJSON(secrets) }}"
    assert text.count("secrets)") == 1  # given to that step alone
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
            async with reporter.step(RUN, "implement", StepExecutor.SHELL, 1) as step:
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


@pytest.mark.real_betterleaks
def test_a_public_value_holding_a_token_is_never_printed() -> None:
    # identifier-shaped: only the scan finds it
    token = "ghp_" + "Zx9Qw3Er7Ty1Ui5Op2As6Df0Gh4Jk8Lm3Nb7"
    event = {"event": "github_job_ended", "run_id": RUN, "reason": token, "exit_code": 0}
    assert public_line(event) == f"github_job_ended run_id={RUN} reason=? exit_code=0"


class _Exchange:
    def __init__(self, *_: object) -> None:
        pass

    async def exchange(self) -> JobCredentials:
        jwt = IssuedJwt("temporal-jwt", datetime.now(UTC))
        return JobCredentials(RUN, "acme", jwt, "fact_run_session")


@pytest.mark.real_betterleaks
async def test_a_job_that_fails_unexpectedly_exits_1_and_uploads_why_never_printing_it(
    settings: Settings, tmp_path: Path, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    uploads: list[bytes] = []

    def store(request: httpx.Request) -> httpx.Response:
        if request.method == "PUT":
            uploads.append(request.read())
            return httpx.Response(200)
        return httpx.Response(200, json={"url": "http://store/job.log"})

    async def broken_docker(*_: object) -> None:
        msg = f"docker info said {TOKEN}"
        raise RuntimeError(msg)

    monkeypatch.setattr(github_job_role, "JobJwts", _Exchange)
    monkeypatch.setattr(github_job_role, "api_http", lambda *_: httpx.AsyncClient(transport=httpx.MockTransport(store)))
    monkeypatch.setattr(github_job_role, "load_version", broken_docker)
    options = GitHubJobOptions(RUN, "f" * 40, "b" * 40, "acme/home", tmp_path)

    assert await run_github_job(options, settings) == 1

    out, err = capfd.readouterr()
    assert TOKEN not in out + err
    assert "Traceback" not in out + err
    assert out.splitlines() == [
        f"fact: github_job_started run_id={RUN}",
        f"fact: github_job_ended run_id={RUN} reason=failed exit_code=1",
    ]
    uploaded = gzip.decompress(uploads[-1]).decode()  # the last upload holds why the job failed and how it ended
    assert all(text in uploaded for text in ("Traceback", "docker info said [scrubbed]", "github_job_ended"))
    assert TOKEN not in uploaded  # the job's log is scrubbed before it is uploaded


async def test_the_job_takes_the_projects_actions_secrets_out_of_its_environment_for_its_harnesses(
    settings: Settings, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[GitHubJobOptions] = []

    async def load(_settings: Settings, _credentials: JobCredentials, options: GitHubJobOptions) -> None:
        seen.append(options)
        msg = "stop here"
        raise RuntimeError(msg)

    store = httpx.MockTransport(lambda _: httpx.Response(200, json={"url": "http://store/job.log"}))
    monkeypatch.setattr(github_job_role, "JobJwts", _Exchange)
    monkeypatch.setattr(github_job_role, "api_http", lambda *_: httpx.AsyncClient(transport=store))
    monkeypatch.setattr(github_job_role, "load_version", load)
    actions = {"github_token": "ghs_x", "CLAUDE_CODE_OAUTH_TOKEN": TOKEN}  # what `${{ toJSON(secrets) }}` gives
    monkeypatch.setenv(JOB_SECRETS_VAR, json.dumps(actions))

    await run_github_job(GitHubJobOptions(RUN, "f" * 40, "b" * 40, "acme/home", tmp_path), settings)

    assert seen[0].secrets == actions  # its version is checked and its harnesses filled from them
    assert JOB_SECRETS_VAR not in os.environ  # no command the job starts inherits them


async def test_the_job_connects_to_its_projects_namespace_with_its_own_credential(
    settings: Settings, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    connected: list[dict[str, str]] = []

    async def load(*_: object) -> None:
        return None

    async def connect(_settings: Settings, **options: str) -> None:
        connected.append(options)
        msg = "stop here"
        raise RuntimeError(msg)

    store = httpx.MockTransport(lambda _: httpx.Response(200, json={"url": "http://store/job.log"}))
    monkeypatch.setattr(github_job_role, "JobJwts", _Exchange)
    monkeypatch.setattr(github_job_role, "api_http", lambda *_: httpx.AsyncClient(transport=store))
    monkeypatch.setattr(github_job_role, "load_version", load)
    monkeypatch.setattr(github_job_role, "connect", connect)

    await run_github_job(GitHubJobOptions(RUN, "f" * 40, "b" * 40, "acme/home", tmp_path), settings)

    assert connected == [{"api_key": "temporal-jwt", "namespace": "fact-acme"}]


@pytest.mark.usefixtures("runs_local")  # the home's pool runs `local`: loaded, then refused as no github pool
async def test_the_job_loads_its_homes_version_from_its_checkout(
    settings: Settings, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    home = HomeRepo(tmp_path)
    sha = home.push({".fact/workflows/hello.py": HELLO})
    checkout = tmp_path / "checkout"
    _git("clone", home.bare.as_uri(), str(checkout), cwd=tmp_path)

    async def built() -> str:
        return "f" * 40

    monkeypatch.setattr(github_job_role, "factory_sha", built)
    jwt = IssuedJwt("temporal-jwt", datetime.now(UTC))
    credentials = JobCredentials(RUN, _project(), jwt, "run-token")
    options = GitHubJobOptions(RUN, "f" * 40, sha, "acme/home", checkout)

    with pytest.raises(JobRefusedError, match="declares no github pool"):  # past `load_home`, on the loaded version
        await load_version(settings, credentials, options)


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
    pool = keyed("acme", RunnerPoolSettings(name="actions", type="github", max_concurrent_runs=1))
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
