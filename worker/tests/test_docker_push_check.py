"""
The check before a push on the `docker` pool: fact's own pinned betterleaks, read-only, in an image that ships none.

The real-Docker test uses a tiny image with git, git-lfs and a bare repository inside standing in for GitHub, and no betterleaks.
"""

import random
import string
import subprocess
import uuid
from collections.abc import AsyncIterator, Iterator
from pathlib import Path

import httpx
import pytest
from docker_env import BASE_IMAGE, needs_docker
from fact.core import betterleaks
from fact.core.activity_contract import PUSH_SECRET_REFUSED
from fact.core.factory_sha import UNKNOWN
from fact.core.git_inputs import PushBranchInput
from fact.core.github.run_access import Access
from fact.core.runner_settings import RunnerPool
from fact.core.settings import Settings
from fact.core.types import RepoCheckout, WorkspaceHandle, WorkspaceSpec
from fact.worker.activities.push import PushActivities
from fact.worker.reporting import StepReporter
from fact.worker.runners import DockerRunner, ExecExit, ExecLine
from fact.worker.runners.docker_cli import container_name, volume_name
from fact.worker.runners.docker_run_args import run_args
from fact.worker.runners.sandbox_git import ENV, SAFE_PATH
from fact.worker.runners.sandbox_tools import docker_betterleaks
from temporalio.exceptions import ApplicationError
from temporalio.testing import ActivityEnvironment

FULL_NAME = "acme/widget"
BRANCH = "fact/task-702"
_RANDOM = random.Random(7020)  # noqa: S311 - made-up tokens, built here so no file holds one
READ_TOKEN = "ghs_" + "".join(_RANDOM.choices(string.ascii_letters + string.digits, k=36))  # the run's read token
FIXTURE_TOKEN = "ghp_" + "".join(_RANDOM.choices(string.ascii_letters + string.digits, k=36))  # held by no one
DOCKERFILE = f"""FROM {BASE_IMAGE}
RUN apk add --no-cache git git-lfs && adduser -D -u 1000 fact && mkdir /workspace && chown fact:fact /workspace
COPY --chown=fact:fact remote.git /srv/remote.git
"""


def test_the_container_mounts_the_tools_volume_read_only_and_fact_starts_its_betterleaks_by_path() -> None:
    pool = RunnerPool(pool="acme/docker")
    args = run_args("r1", "img:tag", pool, [], tools_volume="fact-tools-betterleaks-1-linux-x64")

    mounts = [args[i + 1] for i, a in enumerate(args) if a == "--mount"]
    assert "type=volume,source=fact-tools-betterleaks-1-linux-x64,target=/opt/fact-runner/tools,readonly" in mounts
    tool = docker_betterleaks()
    assert tool.command[:2] == (ENV, f"PATH={SAFE_PATH}")  # the git it starts is /usr/bin/git, not the agent's
    assert tool.command[-1] == "/opt/fact-runner/tools/betterleaks"
    assert tool.null == "/dev/null"


def _run(*args: str, cwd: Path | None = None, check: bool = True) -> str:
    result = subprocess.run(list(args), cwd=cwd, capture_output=True, text=True, check=check)  # noqa: S603
    return result.stdout.strip()


@pytest.fixture(scope="module")
def image(tmp_path_factory: pytest.TempPathFactory) -> Iterator[str]:
    context = tmp_path_factory.mktemp("image")
    seed = context / "seed"
    _run("git", "init", "-b", "main", str(seed))
    (seed / "README.md").write_text("hello\n", encoding="utf-8")
    _run("git", "-c", "user.name=s", "-c", "user.email=s@example.com", "add", ".", cwd=seed)
    _run("git", "-c", "user.name=s", "-c", "user.email=s@example.com", "commit", "-m", "init", cwd=seed)
    _run("git", "clone", "--bare", str(seed), str(context / "remote.git"))
    (context / "Dockerfile").write_text(DOCKERFILE, encoding="utf-8")
    tag = f"fact-test/push-check:{uuid.uuid4().hex[:12]}"
    _run("docker", "build", "--quiet", "--tag", tag, str(context))
    yield tag
    _run("docker", "image", "rm", "--force", tag, check=False)


class RunGitHub:
    async def token(self, run_id: str, repositories: list[str], access: Access) -> str:  # noqa: ARG002
        return READ_TOKEN if access == "read" else "a write token"

    async def identity(self) -> tuple[str, str]:
        return "fact[bot]", "1+fact[bot]@users.noreply.github.com"

    async def revoke(self, token: str) -> None:
        pass

    def held_tokens(self, run_id: str) -> list[str]:  # noqa: ARG002 - every command of the run gets the one token
        return [READ_TOKEN]


@pytest.fixture
async def api_run_id(client: httpx.AsyncClient) -> AsyncIterator[str]:
    body = {"workflow_id": "wf-push", "project": "fact", "task_key": "gh:acme/widget#702", "workflow_type": "standard"}
    run = (await client.post("/api/v1/run-records", json=body)).json()["id"]
    yield run
    _run("docker", "rm", "--force", container_name(run), check=False)
    _run("docker", "volume", "rm", "--force", volume_name(run), check=False)


async def _out(runner: DockerRunner, handle: WorkspaceHandle, *argv: str) -> tuple[int, str]:
    items = [i async for i in runner.exec(handle, list(argv), cwd="widget")]
    end = items[-1]
    assert isinstance(end, ExecExit)
    return end.exit_code, "\n".join(i.text for i in items if isinstance(i, ExecLine))


@needs_docker
@pytest.mark.timeout(300)
async def test_on_docker_the_pinned_read_only_betterleaks_refuses_a_held_secret_and_passes_a_fixture(
    settings: Settings, image: str, client: httpx.AsyncClient, api_run_id: str, tmp_path: Path
) -> None:
    pool = RunnerPool(pool="acme/docker", memory="512m", cpus=1, pids=256)
    github = RunGitHub()
    runner = DockerRunner(
        settings,
        {"tiny": image},
        pool,
        remote_url=lambda _n: "file:///srv/remote.git",
        github=github,
        harness_sha=UNKNOWN,
    )
    repo = RepoCheckout(full_name=FULL_NAME, default_branch="main", branch=BRANCH)
    handle = await runner.prepare(
        WorkspaceSpec(run_id=api_run_id, task_key="gh:acme/widget#702", repos=[repo], sandbox="tiny")
    )
    push = PushActivities(runner, github, StepReporter("http://test", client, log_dir=tmp_path), held=dict)
    spec = PushBranchInput(run_id=api_run_id, handle=handle, repo=FULL_NAME, branch=BRANCH, default_branch="main")

    assert (await _out(runner, handle, "sh", "-c", "command -v betterleaks"))[0] != 0  # the image ships none
    tools = "/opt/fact-runner/tools"
    assert (await _out(runner, handle, "touch", f"{tools}/betterleaks"))[0] != 0  # read-only
    assert (await _out(runner, handle, f"{tools}/betterleaks", "version")) == (0, betterleaks.VERSION)

    commit = f"echo \"T = '{FIXTURE_TOKEN}'\" > fixture.py && git add . && git commit -qm fixture && git rev-parse HEAD"
    code, head = await _out(runner, handle, "sh", "-c", commit)
    assert code == 0, head
    assert await ActivityEnvironment().run(push.push_branch, spec) == head.splitlines()[-1]

    leak = f"echo 'x = 1' > leak.txt && echo '{READ_TOKEN}' >> leak.txt && git add . && git commit -qm leak"
    assert (await _out(runner, handle, "sh", "-c", leak))[0] == 0
    with pytest.raises(ApplicationError) as refused:
        await ActivityEnvironment().run(push.push_branch, spec.model_copy(update={"attempt": 2}))

    assert refused.value.type == PUSH_SECRET_REFUSED
    assert "leak.txt, line 2: GitHub token (read)" in refused.value.message
    assert READ_TOKEN not in refused.value.message
