"""An agent step on DockerRunner against real Docker: `claude` is a fake inside the test image, replaying a stream."""

import json
import shutil
import subprocess
import uuid
from collections.abc import AsyncIterator, Iterator
from pathlib import Path

import httpx
import pytest
from docker_env import BASE_IMAGE, needs_docker
from fact.core.activity_contract import AgentStepInput, SessionFileInput, ShellStepInput
from fact.core.artifacts import session_key
from fact.core.enums import StepOutcome
from fact.core.pools import RunnerPoolSettings
from fact.core.settings import Settings
from fact.core.types import RepoCheckout, Route, StepResult, Task, WorkspaceHandle, WorkspaceSpec
from fact.worker.activities.agent import AgentActivities
from fact.worker.activities.sessions import SessionActivities
from fact.worker.activities.shell import ShellActivities
from fact.worker.harnesses import ClaudeCodeHarness
from fact.worker.reporting import StepReporter
from fact.worker.runners import DockerRunner, ExecLine
from fact.worker.runners.docker_cli import container_name, volume_name
from temporalio.testing import ActivityEnvironment

FIXTURES = Path(__file__).parent / "fixtures"
FULL_NAME = "acme/widget"
OAUTH = "sk-ant-oat01-fake-4c1d"
SESSION = "80ea6d1c-fe93-46a2-866a-e0872757af8d"  # the session id of claude_stream_ok.jsonl
ANSWER = {"status": "done", "summary": "Did it in the container."}
TASK = Task(key="gh:acme/widget#148", id="148", title="Run in the container")
# a check that passes only where the clone is: in the container, at /workspace/widget
REPO_YAML = 'lint:\n  - [sh, -c, "test \\"$(pwd)\\" = /workspace/widget"]\n'
DOCKERFILE = f"""FROM {BASE_IMAGE}
RUN apk add --no-cache git git-lfs python3 && adduser -D -u 1000 fact && mkdir /workspace && chown fact:fact /workspace
COPY --chown=fact:fact remote.git /srv/remote.git
COPY fake_claude.py stream.jsonl /opt/fake/
COPY claude /usr/local/bin/claude
RUN chmod 755 /usr/local/bin/claude
ENV FAKE_STREAM=/opt/fake/stream.jsonl FAKE_RECORD=/tmp/fake-record.json
"""

pytestmark = [needs_docker, pytest.mark.timeout(300)]  # the first test builds the image


def _run(*args: str, cwd: Path | None = None, check: bool = True) -> str:
    result = subprocess.run(list(args), cwd=cwd, capture_output=True, text=True, check=check)  # noqa: S603
    return result.stdout.strip()


def _stream_with_answer() -> str:
    """Return the recorded OK stream, its result carrying the structured answer `--json-schema` asks for."""
    lines = (FIXTURES / "claude_stream_ok.jsonl").read_text(encoding="utf-8").splitlines()
    result = json.loads(lines[-1])
    lines[-1] = json.dumps({**result, "structured_output": ANSWER})
    return "\n".join(lines) + "\n"


@pytest.fixture(scope="module")
def image(tmp_path_factory: pytest.TempPathFactory) -> Iterator[str]:
    """Build the test image: `main` with an `implement` prompt in /srv/remote.git, and the fake `claude` on PATH."""
    context = tmp_path_factory.mktemp("agent-image")
    seed = context / "seed"
    _run("git", "init", "-b", "main", str(seed))
    prompts = seed / ".fact" / "prompts"
    prompts.mkdir(parents=True)
    (prompts / "implement.md").write_text("Implement $task_id in $workspace\n", encoding="utf-8")
    (seed / ".fact" / "repo.yaml").write_text(REPO_YAML, encoding="utf-8")
    _run("git", "-C", str(seed), "add", ".")
    _run("git", "-C", str(seed), "-c", "user.name=seed", "-c", "user.email=seed@example.com", "commit", "-m", "init")
    _run("git", "clone", "--bare", str(seed), str(context / "remote.git"))
    shutil.copy(FIXTURES / "fake_claude.py", context / "fake_claude.py")
    (context / "stream.jsonl").write_bytes(_stream_with_answer().encode("utf-8"))
    (context / "claude").write_bytes(b'#!/bin/sh\nexec python3 /opt/fake/fake_claude.py "$@"\n')
    (context / "Dockerfile").write_text(DOCKERFILE, encoding="utf-8")
    tag = f"fact-test/docker-agent:{uuid.uuid4().hex[:12]}"
    _run("docker", "build", "--quiet", "--tag", tag, str(context))
    yield tag
    _run("docker", "image", "rm", "--force", tag, check=False)


@pytest.fixture
async def run_id(client: httpx.AsyncClient) -> AsyncIterator[str]:
    """Create a run the API knows, so its steps are recorded; its container and volume are removed afterwards."""
    body = {"workflow_id": "wf-agent", "project": "fact", "task_key": TASK.key, "workflow_type": "standard"}
    run = (await client.post("/api/v1/run-records", json=body)).json()["id"]
    yield run
    _run("docker", "rm", "--force", container_name(run), check=False)
    _run("docker", "volume", "rm", "--force", volume_name(run), check=False)


class Sandbox:
    """The run's container, and an agent step on it with Claude Code as the harness."""

    def __init__(self, settings: Settings, image: str, client: httpx.AsyncClient, tmp_path: Path) -> None:
        pool = RunnerPoolSettings(name="docker", kind="docker", memory="512m", cpus=1, pids=256)
        self.runner = DockerRunner(settings, {"agent": image}, pool, remote_url=lambda _n: "file:///srv/remote.git")
        harness = ClaudeCodeHarness(self.runner, oauth_token=OAUTH)
        reporter = StepReporter("http://test", client, log_dir=tmp_path / "logs")
        self.agent = AgentActivities({harness.name: harness}, reporter, self.runner)
        self.sessions = SessionActivities({harness.name: harness}, reporter)
        self.shell = ShellActivities(self.runner, reporter)
        self.client = client

    async def prepare(self, run_id: str) -> WorkspaceHandle:
        repo = RepoCheckout(full_name=FULL_NAME, default_branch="main", branch="fact/gh-148", role="app")
        return await self.runner.prepare(WorkspaceSpec(run_id=run_id, task_key=TASK.key, repos=[repo], sandbox="agent"))

    async def step(self, handle: WorkspaceHandle, attempt: int = 1, resume: str | None = None) -> StepResult:
        spec = AgentStepInput(
            run_id=handle.run_id,
            stage_id="implement",
            attempt=attempt,
            handle=handle,
            task=TASK,
            prompt_name="implement",
            defaults=Route(harness="claude-code", model="sonnet"),
            resume_session_id=resume,
            context="the worker restarted",
        )
        return await ActivityEnvironment().run(self.agent.agent_step, spec)

    async def out(self, handle: WorkspaceHandle, *argv: str) -> str:
        lines = [i.text async for i in self.runner.exec(handle, list(argv)) if isinstance(i, ExecLine)]
        return "\n".join(lines)


@pytest.fixture
def sandbox(settings: Settings, image: str, client: httpx.AsyncClient, tmp_path: Path) -> Sandbox:
    return Sandbox(settings, image, client, tmp_path)


async def test_agent_step_runs_claude_in_the_container_and_records_its_result(sandbox: Sandbox, run_id: str) -> None:
    handle = await sandbox.prepare(run_id)

    result = await sandbox.step(handle)

    assert (result.outcome, result.summary, result.session_id) == (StepOutcome.PASSED, ANSWER["summary"], SESSION)
    (step,) = (await sandbox.client.get(f"/api/v1/runs/{run_id}")).json()["steps"]
    assert (step["harness"], step["model"], step["tokens_out"]) == ("claude-code", "sonnet", 4)
    assert step["tokens_in"] == 2 + 19489 + 13121
    assert float(step["cost_usd"]) == pytest.approx(0.00403121, abs=1e-6)  # stored to the micro-dollar
    transcript = (await sandbox.client.get(f"/api/v1/artifacts/{step['transcript_ref']}")).text
    assert json.loads(transcript.splitlines()[0])["session_id"] == SESSION  # written on the host from the stream

    record = json.loads(await sandbox.out(handle, "cat", "/tmp/fake-record.json"))  # noqa: S108 - the container's /tmp
    assert record["prompt"] == "Implement 148 in /workspace\n"  # the prompt from the clone in the container
    assert record["argv"][record["argv"].index("--permission-mode") + 1] == "bypassPermissions"
    assert (record["oauth_token"], record["config_dir"]) == (OAUTH, "/workspace/.claude-config")
    # the token reached the agent command alone: not another command, nor the container's config
    assert await sandbox.out(handle, "sh", "-c", 'echo "${CLAUDE_CODE_OAUTH_TOKEN:-unset}"') == "unset"
    assert OAUTH not in _run("docker", "inspect", container_name(run_id))
    mounts = json.loads(_run("docker", "inspect", "--format", "{{json .Mounts}}", container_name(run_id)))
    assert [(m["Type"], m["Destination"]) for m in mounts] == [("volume", "/workspace")]  # no host path, no ~/.claude


async def test_a_session_resumed_after_a_container_restart_finds_its_store(sandbox: Sandbox, run_id: str) -> None:
    handle = await sandbox.prepare(run_id)
    first = await sandbox.step(handle)
    _run("docker", "stop", "--time", "1", container_name(run_id))

    resumed = await sandbox.step(handle, attempt=2, resume=first.session_id)
    unknown = await sandbox.step(handle, attempt=3, resume="no-such-session")

    assert resumed.outcome == StepOutcome.PASSED
    assert unknown.outcome == StepOutcome.FAILED_ERROR  # the fake does check the store
    assert "No conversation found" in unknown.summary


async def test_a_check_reads_the_repo_config_of_the_clone_in_the_container(sandbox: Sandbox, run_id: str) -> None:
    handle = await sandbox.prepare(run_id)
    spec = ShellStepInput(run_id=run_id, stage_id="checks", attempt=1, handle=handle, repo=FULL_NAME, check="lint")

    result = await ActivityEnvironment().run(sandbox.shell.shell_step, spec)

    assert result.outcome == StepOutcome.PASSED, result.summary


async def test_a_session_saved_before_the_teardown_resumes_in_a_fresh_container(sandbox: Sandbox, run_id: str) -> None:
    handle = await sandbox.prepare(run_id)
    first = await sandbox.step(handle)
    assert first.session_id is not None
    spec = SessionFileInput(
        run_id=run_id,
        handle=handle,
        stage_id="implement",
        session_id=first.session_id,
        key=session_key(run_id, first.session_id),
        defaults=Route(harness="claude-code", model="sonnet"),
    )

    assert await ActivityEnvironment().run(sandbox.sessions.save_session, spec)
    await sandbox.runner.teardown(handle)  # what a long wait does once the session is saved
    assert _run("docker", "container", "inspect", container_name(run_id), check=False) in {"", "[]"}
    assert run_id not in _run("docker", "volume", "ls", "--quiet", "--filter", f"name={volume_name(run_id)}")
    fresh = await sandbox.prepare(run_id)
    await ActivityEnvironment().run(sandbox.sessions.restore_session, spec.model_copy(update={"handle": fresh}))
    resumed = await sandbox.step(fresh, attempt=2, resume=first.session_id)

    assert resumed.outcome == StepOutcome.PASSED, resumed.summary  # the fake finds the session in its store
