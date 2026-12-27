"""
An agent step on DockerRunner against real Docker: the harness is a fake inside the test image, by the protocol.

The harness command, its protocol files and the session files its result names are all in the run's container.
"""

import json
import shutil
import subprocess
import uuid
from collections.abc import AsyncIterator, Iterator
from pathlib import Path

import httpx
import pytest
from docker_env import BASE_IMAGE, needs_docker
from fact.core.artifacts import session_key
from fact.core.enums import StepOutcome
from fact.core.factory_sha import UNKNOWN
from fact.core.harness_protocol import HarnessResult
from fact.core.runner_settings import RunnerPool
from fact.core.session_inputs import SessionFileInput
from fact.core.settings import Settings
from fact.core.step_inputs import AgentStepInput, ShellStepInput
from fact.core.types import RepoCheckout, StepResult, Task, WorkspaceHandle, WorkspaceSpec
from fact.sdk import claude_code
from fact.worker.activities.agent import AgentActivities
from fact.worker.activities.sessions import SessionActivities
from fact.worker.activities.shell import ShellActivities
from fact.worker.prompts import task_block
from fact.worker.reporting import StepReporter
from fact.worker.runners import DockerRunner, ExecLine
from fact.worker.runners.docker_cli import container_name, volume_name
from temporalio.testing import ActivityEnvironment

FIXTURES = Path(__file__).parent / "fixtures"
FULL_NAME = "acme/widget"
OAUTH = "sk-ant-oat01-" + "fake-4c1d"
SESSION = "80ea6d1c-fe93-46a2-866a-e0872757af8d"
SESSION_FILE = f"/workspace/.claude-config/projects/-workspace/{SESSION}.jsonl"  # on the run's volume
ANSWER = {"status": "done", "summary": "Did it in the container."}
USAGE = {"tokens_in": 32612, "tokens_out": 4, "cache_read_tokens": 13121, "cache_write_tokens": 19489}
RAW_LINE = json.dumps({"type": "system", "subtype": "init", "session_id": SESSION})
TASK = Task(key="gh:acme/widget#148", id="148", title="Run in the container")
# a check that passes only where the clone is: in the container, at /workspace/widget
REPO_YAML = 'lint:\n  - [sh, -c, "test \\"$(pwd)\\" = /workspace/widget"]\n'
DOCKERFILE = f"""FROM {BASE_IMAGE}
RUN apk add --no-cache git git-lfs python3 && adduser -D -u 1000 fact && mkdir /workspace && chown fact:fact /workspace
COPY --chown=fact:fact remote.git /srv/remote.git
COPY fake_harness.py script.json /opt/fake/
"""
RECORD = "/tmp/fake-record.jsonl"  # noqa: S108 - the container's /tmp
HARNESS = ["python3", "/opt/fake/fake_harness.py", "/opt/fake/script.json"]

pytestmark = [needs_docker, pytest.mark.timeout(300)]  # the first test builds the image


def _run(*args: str, cwd: Path | None = None, check: bool = True) -> str:
    result = subprocess.run(list(args), cwd=cwd, capture_output=True, text=True, check=check)  # noqa: S603
    return result.stdout.strip()


def _script() -> str:
    """Return the fake harness's script: an answered session whose file is on the volume, resumed only when it is there."""
    result = HarnessResult(
        end="answered",
        answer=ANSWER,
        session_id=SESSION,
        session_files=[SESSION_FILE],
        usage={**USAGE, "cost_usd": 0.00403121},
    )
    script = {
        "record": RECORD,
        "raw": [RAW_LINE],
        "events": [json.dumps({"event": "session", "session_id": SESSION})],
        "session_files": {SESSION_FILE: RAW_LINE + "\n"},
        "resume_check": True,
        "result": result.model_dump(mode="json"),
    }
    return json.dumps(script)


async def _fake(_spec: AgentStepInput) -> list[str]:
    return HARNESS


@pytest.fixture(scope="module")
def image(tmp_path_factory: pytest.TempPathFactory) -> Iterator[str]:
    """Build the test image: `main` with an `implement` prompt in /srv/remote.git, and the fake harness."""
    context = tmp_path_factory.mktemp("agent-image")
    seed = context / "seed"
    _run("git", "init", "-b", "main", str(seed))
    prompts = seed / ".fact" / "prompts"
    prompts.mkdir(parents=True)
    (prompts / "implement.md").write_text("Implement it in $workspace\n", encoding="utf-8")
    (seed / ".fact" / "repo.yaml").write_text(REPO_YAML, encoding="utf-8")
    _run("git", "-C", str(seed), "add", ".")
    _run("git", "-C", str(seed), "-c", "user.name=seed", "-c", "user.email=seed@example.com", "commit", "-m", "init")
    _run("git", "clone", "--bare", str(seed), str(context / "remote.git"))
    shutil.copy(FIXTURES / "fake_harness.py", context / "fake_harness.py")
    (context / "script.json").write_text(_script(), encoding="utf-8")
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
    """The run's container, and an agent step on it with the fake harness."""

    def __init__(self, settings: Settings, image: str, client: httpx.AsyncClient, tmp_path: Path) -> None:
        pool = RunnerPool(pool="acme/docker", memory="512m", cpus=1, pids=256)
        self.runner = DockerRunner(
            settings, {"agent": image}, pool, remote_url=lambda _n: "file:///srv/remote.git", harness_sha=UNKNOWN
        )
        reporter = StepReporter("http://test", client, log_dir=tmp_path / "logs")
        secrets = {"CLAUDE_CODE_OAUTH_TOKEN": OAUTH}  # what the pool gives harness commands
        self.agent = AgentActivities(reporter, self.runner, secrets=lambda: secrets, command=_fake, follow_interval=0.1)
        self.sessions = SessionActivities(self.runner, reporter)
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
            harness=claude_code(),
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


async def test_an_agent_step_runs_its_harness_in_the_container_and_records_its_result(
    sandbox: Sandbox, run_id: str
) -> None:
    handle = await sandbox.prepare(run_id)

    result = await sandbox.step(handle)

    assert (result.outcome, result.summary, result.session_id) == (StepOutcome.PASSED, ANSWER["summary"], SESSION)
    (step,) = (await sandbox.client.get(f"/api/v1/runs/{run_id}")).json()["steps"]
    assert (step["harness"], step["model"], step["tokens_out"]) == ("claude-code", "sonnet", 4)
    assert step["tokens_in"] == 2 + 19489 + 13121
    assert float(step["cost_usd"]) == pytest.approx(0.00403121, abs=1e-6)  # stored to the micro-dollar
    transcript = (await sandbox.client.get(f"/api/v1/artifacts/{step['transcript_ref']}")).text
    assert transcript.splitlines() == [RAW_LINE]  # written on the host from the harness's stdout
    events = await sandbox.client.get(f"/api/v1/artifacts/runs/{run_id}/implement/1/events.jsonl")
    assert json.loads(events.text.splitlines()[0])["session_id"] == SESSION  # read from the container

    records = await sandbox.out(handle, "cat", RECORD)
    (record,) = [json.loads(line) for line in records.splitlines()]
    assert (
        record["request"]["prompt"] == f"{task_block(TASK)}Implement it in /workspace\n"
    )  # the clone's prompt, in the container
    assert (record["request"]["isolation"], record["cwd"]) == ("container", "/workspace")
    assert record["env"]["CLAUDE_CODE_OAUTH_TOKEN"] == OAUTH
    assert record["env"]["FACT_HARNESS_REQUEST"] == "/workspace/.fact-harness/implement-1/request.json"
    # the token reached the harness command alone: not another command, nor the container's config
    assert await sandbox.out(handle, "sh", "-c", 'echo "${CLAUDE_CODE_OAUTH_TOKEN:-unset}"') == "unset"
    assert OAUTH not in _run("docker", "inspect", container_name(run_id))
    mounts = json.loads(_run("docker", "inspect", "--format", "{{json .Mounts}}", container_name(run_id)))
    # no host path, no ~/.claude: the run's volume, and fact's tools read-only
    assert sorted((m["Type"], m["Destination"], m["RW"]) for m in mounts) == [
        ("volume", "/opt/fact-runner/tools", False),
        ("volume", "/workspace", True),
    ]


async def test_a_session_resumed_after_a_container_restart_finds_its_store(sandbox: Sandbox, run_id: str) -> None:
    handle = await sandbox.prepare(run_id)
    first = await sandbox.step(handle)
    _run("docker", "stop", "--time", "1", container_name(run_id))

    resumed = await sandbox.step(handle, attempt=2, resume=first.session_id)
    unknown = await sandbox.step(handle, attempt=3, resume="no-such-session")

    assert resumed.outcome == StepOutcome.PASSED
    assert unknown.outcome == StepOutcome.FAILED_ERROR  # the fake does check the session's file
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
    )

    assert await ActivityEnvironment().run(sandbox.sessions.save_session, spec)
    await sandbox.runner.teardown(handle)  # what a long wait does once the session is saved
    assert _run("docker", "container", "inspect", container_name(run_id), check=False) in {"", "[]"}
    assert run_id not in _run("docker", "volume", "ls", "--quiet", "--filter", f"name={volume_name(run_id)}")
    fresh = await sandbox.prepare(run_id)
    await ActivityEnvironment().run(sandbox.sessions.restore_session, spec.model_copy(update={"handle": fresh}))
    resumed = await sandbox.step(fresh, attempt=2, resume=first.session_id)

    assert resumed.outcome == StepOutcome.PASSED, resumed.summary  # the fake finds the session where it was named
