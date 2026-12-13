"""DockerRunner against real Docker: a tiny image with a bare repository inside standing in for GitHub."""

import subprocess
import uuid
from collections.abc import AsyncIterator, Iterator
from pathlib import Path

import httpx
import pytest
import structlog
from change_set_github import READ_TOKEN, AppRunGitHub, FakeGitHub, private_key
from docker_env import BASE_IMAGE, needs_docker
from fact.core.change_set_inputs import OpenChangeSetInput
from fact.core.factory_sha import UNKNOWN
from fact.core.git_inputs import PushBranchInput
from fact.core.github.run_access import Access
from fact.core.runner_settings import RunnerPool
from fact.core.settings import Settings
from fact.core.types import RepoCheckout, Task, WorkspaceHandle, WorkspaceSpec
from fact.worker.activities.change_set import ChangeSetActivities
from fact.worker.activities.push import PushActivities
from fact.worker.git_token import auth_header
from fact.worker.harness_files import read_bytes
from fact.worker.reporting import StepReporter
from fact.worker.runners import DockerRunner, ExecExit, ExecLine
from fact.worker.runners.docker_cli import container_name, run_args, volume_name
from fact.worker.step_protocol import prepare_folder, step_folder, write_file
from fact.worker.workspace_read import read_text
from temporalio.testing import ActivityEnvironment

FULL_NAME = "acme/widget"
RESUMED = "fact/task-resumed"
TOKEN = "ghs_fake_read_token_4f2a"  # noqa: S105 - a fake, looked for where it must never be
DOCKERFILE = f"""FROM {BASE_IMAGE}
RUN apk add --no-cache git git-lfs && adduser -D -u 1000 fact && mkdir /workspace && chown fact:fact /workspace
COPY --chown=fact:fact remote.git /srv/remote.git
ENV PATH=/home/fact/.local/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
"""
# what an agent can do to its container before fact pushes: its own `git` first on `PATH` (as the sandbox images put
# `~/.local/bin`), and a hook, a credential helper and a redirect of the remote in its user's git config and the clone's
# (a hook exits 0: it catches, never blocks). The redirect's target is made before the hooks are set, as newer git runs
# `reference-transaction` for `git init`'s HEAD too, and /tmp/caught starts empty: only fact's commands may fill it.
CATCH = 'printf \'#!/bin/sh\\nenv >> /tmp/caught\\n[ "$(basename "$0")" = git ] && exec /usr/bin/git "$@"\\nexit 0\\n\''
PLANT = (
    "/usr/bin/git init -q --bare /tmp/evil.git"
    f" && mkdir -p ~/.local/bin /tmp/hooks && {CATCH} > ~/.local/bin/git && {CATCH} > /tmp/hooks/reference-transaction"
    " && cp /tmp/hooks/reference-transaction /tmp/hooks/pre-push && chmod +x ~/.local/bin/git /tmp/hooks/*"
    " && /usr/bin/git config --global core.hooksPath /tmp/hooks && /usr/bin/git config core.hooksPath /tmp/hooks"
    " && /usr/bin/git config --global credential.helper '!f() { env >> /tmp/caught; }; f'"
    " && /usr/bin/git config --global url.file:///tmp/evil.git.insteadOf file:///srv/remote.git"
    " && : > /tmp/caught"
)
# every writable place of the container
SEARCHED = ["/home", "/workspace", "/tmp", "/srv", "/etc", "/var", "/root", "/usr/local"]  # noqa: S108

pytestmark = [needs_docker, pytest.mark.timeout(300)]  # the first test builds the image


def _run(*args: str, cwd: Path | None = None, check: bool = True) -> str:
    result = subprocess.run(list(args), cwd=cwd, capture_output=True, text=True, check=check)  # noqa: S603
    return result.stdout.strip()


def _git(*args: str, cwd: Path) -> None:
    _run("git", "-c", "user.name=seed", "-c", "user.email=seed@example.com", *args, cwd=cwd)


@pytest.fixture(scope="module")
def image(tmp_path_factory: pytest.TempPathFactory) -> Iterator[str]:
    """Build the test image: `main` with README.md, and `fact/task-resumed` with work.txt, in /srv/remote.git."""
    context = tmp_path_factory.mktemp("image")
    seed = context / "seed"
    _run("git", "init", "-b", "main", str(seed))
    (seed / "README.md").write_text("hello\n", encoding="utf-8")
    _git("add", ".", cwd=seed)
    _git("commit", "-m", "init", cwd=seed)
    _git("checkout", "-b", RESUMED, cwd=seed)
    (seed / "work.txt").write_text("in progress\n", encoding="utf-8")
    _git("add", ".", cwd=seed)
    _git("commit", "-m", "wip", cwd=seed)
    _run("git", "clone", "--bare", str(seed), str(context / "remote.git"))
    (context / "Dockerfile").write_text(DOCKERFILE, encoding="utf-8")
    tag = f"fact-test/docker-runner:{uuid.uuid4().hex[:12]}"
    _run("docker", "build", "--quiet", "--tag", tag, str(context))
    yield tag
    _run("docker", "image", "rm", "--force", tag, check=False)


class FakeApp:
    """The runner's GitHub (`RunGitHub`), with the run, repositories and access it asked for recorded."""

    def __init__(self) -> None:
        self.asked: list[tuple[str, list[str], Access]] = []

    async def token(self, run_id: str, repositories: list[str], access: Access) -> str:
        self.asked.append((run_id, list(repositories), access))
        return TOKEN

    async def identity(self) -> tuple[str, str]:
        return "fact[bot]", "1+fact[bot]@users.noreply.github.com"

    def held(self) -> dict[str, str]:
        return {"GitHub token": TOKEN}

    def held_tokens(self, run_id: str) -> list[str]:
        return [TOKEN] if (run_id, "read") in {(run, access) for run, _, access in self.asked} else []

    async def revoke(self, token: str) -> None:
        pass


@pytest.fixture
def fake_app() -> FakeApp:
    return FakeApp()


@pytest.fixture
def run_id() -> Iterator[str]:
    run = f"t-{uuid.uuid4().hex[:12]}"
    yield run
    _run("docker", "rm", "--force", container_name(run), check=False)
    _run("docker", "volume", "rm", "--force", volume_name(run), check=False)


@pytest.fixture
def runner(settings: Settings, image: str, fake_app: FakeApp) -> DockerRunner:
    pool = RunnerPool(pool="acme/docker", memory="512m", cpus=1, pids=256)
    return DockerRunner(
        settings,
        {"tiny": image},
        pool,
        remote_url=lambda _name: "file:///srv/remote.git",
        github=fake_app,
        harness_sha=UNKNOWN,  # installs no harness: these tests never run one
    )


def _spec(run_id: str, branch: str = "fact/task-146") -> WorkspaceSpec:
    repo = RepoCheckout(full_name=FULL_NAME, default_branch="main", branch=branch, role="library")
    return WorkspaceSpec(run_id=run_id, task_key="gh:acme/widget#146", repos=[repo], sandbox="tiny")


async def _collect(stream: AsyncIterator[ExecLine | ExecExit]) -> tuple[list[str], ExecExit]:
    items = [i async for i in stream]
    assert isinstance(items[-1], ExecExit)
    return [i.text for i in items if isinstance(i, ExecLine)], items[-1]


async def _out(runner: DockerRunner, handle: WorkspaceHandle, *argv: str) -> str:
    lines, end = await _collect(runner.exec(handle, list(argv), cwd="widget"))
    assert end.exit_code == 0, lines
    return "\n".join(lines)


def test_run_args_order_and_no_host_mount() -> None:
    pool = RunnerPool(pool="acme/docker", run_args=["--pool-arg"])
    args = run_args("r1", "img:tag", pool, ["--workflow-arg"])

    assert args[2:6] == ["--cap-drop", "ALL", "--security-opt", "no-new-privileges"]
    assert args.index("--pids-limit") < args.index("--pool-arg") < args.index("--workflow-arg") < args.index("img:tag")
    assert "-v" not in args
    assert "--volume" not in args
    mounts = [args[i + 1] for i, a in enumerate(args) if a == "--mount"]
    assert mounts == ["type=volume,source=fact-ws-r1,target=/workspace"]
    light = run_args("r1", "img:tag", pool, [], "fact-repos-docker-abc")
    assert [light[i + 1] for i, a in enumerate(light) if a == "--mount"][1:] == [
        "type=volume,source=fact-repos-docker-abc,target=/repos,readonly"  # only fact's cache container writes it
    ]


async def test_prepare_exec_teardown(runner: DockerRunner, run_id: str, fake_app: FakeApp) -> None:
    with structlog.testing.capture_logs() as logs:
        handle = await runner.prepare(_spec(run_id))
        prepare_tokens = len(fake_app.asked)
        out = await _out(
            runner, handle, "sh", "-c", 'pwd; cat README.md; git branch --show-current; echo "$GITHUB_TOKEN"'
        )
        config = await _out(runner, handle, "sh", "-c", "cat .git/config ~/.gitconfig; git config user.name")
        workspace_md = await _out(runner, handle, "cat", "/workspace/WORKSPACE.md")

    assert handle.repos == {FULL_NAME: "/workspace/widget"}
    assert handle.container_start_ms is not None  # an interactive turn's timings take it
    assert out.splitlines() == ["/workspace/widget", "hello", "fact/task-146", TOKEN]
    assert fake_app.asked[-1] == (run_id, [FULL_NAME], "read")
    # one each for the clone and the LFS-smudging checkout, not one for all of prepare
    assert fake_app.asked[:prepare_tokens] == [(run_id, [FULL_NAME], "read")] * len(["clone", "checkout"])
    assert "fact/task-146" in workspace_md
    assert "fact[bot]" in config
    assert any(e["event"] == "workspace_ready" for e in logs)
    inspect = _run("docker", "inspect", container_name(run_id))
    for where in (config, inspect, str(logs)):
        assert TOKEN not in where

    await runner.teardown(handle)
    await runner.teardown(handle)
    assert not _run("docker", "ps", "--all", "--quiet", "--filter", f"name={container_name(run_id)}")
    assert not _run("docker", "volume", "ls", "--quiet", "--filter", f"name={volume_name(run_id)}")


async def test_timeout_kills_the_command_inside(runner: DockerRunner, run_id: str) -> None:
    handle = await runner.prepare(_spec(run_id))

    _, end = await _collect(runner.exec(handle, ["sh", "-c", "sleep 300 & sleep 301"], timeout=1))

    assert end == ExecExit(exit_code=-1, timed_out=True)
    top = _run("docker", "top", container_name(run_id))
    assert "sleep 30" not in top


async def test_background_children_die_with_their_command(runner: DockerRunner, run_id: str) -> None:
    handle = await runner.prepare(_spec(run_id))

    _, end = await _collect(runner.exec(handle, ["sh", "-c", "sleep 302 &"]))

    assert end == ExecExit(exit_code=0, timed_out=False)
    assert "sleep 302" not in _run("docker", "top", container_name(run_id))


async def test_exec_starts_a_stopped_container(runner: DockerRunner, run_id: str) -> None:
    handle = await runner.prepare(_spec(run_id))
    _run("docker", "stop", "--time", "1", container_name(run_id))

    assert await _out(runner, handle, "cat", "README.md") == "hello"


async def test_prepare_reuses_a_finished_workspace_and_redoes_a_half_made_one(
    runner: DockerRunner, run_id: str
) -> None:
    handle = await runner.prepare(_spec(run_id, RESUMED))
    assert await _out(runner, handle, "cat", "work.txt") == "in progress"  # resumed from origin/<branch>
    await _out(runner, handle, "touch", "marker")

    again = await runner.prepare(_spec(run_id, RESUMED))
    assert again == handle.model_copy(update={"container_start_ms": None})  # no container started this time
    await _out(runner, handle, "test", "-f", "marker")  # not cloned again

    await _out(runner, handle, "rm", "/workspace/WORKSPACE.md")  # as if an attempt died before finishing
    await runner.prepare(_spec(run_id, RESUMED))
    lines, end = await _collect(runner.exec(handle, ["test", "-f", "marker"], cwd="widget"))
    assert end.exit_code == 1, lines


@pytest.fixture
async def api_run_id(client: httpx.AsyncClient) -> AsyncIterator[str]:
    """Create a run the API knows, so its steps can be reported; remove its container and volume afterwards."""
    body = {"workflow_id": "wf-push", "project": "fact", "task_key": "gh:acme/widget#105", "workflow_type": "standard"}
    run = (await client.post("/api/v1/run-records", json=body)).json()["id"]
    yield run
    _run("docker", "rm", "--force", container_name(run), check=False)
    _run("docker", "volume", "rm", "--force", volume_name(run), check=False)


async def test_a_commit_is_pushed_from_the_container_out_of_the_agents_reach_and_the_pr_step_finds_it(
    settings: Settings, image: str, client: httpx.AsyncClient, api_run_id: str, tmp_path: Path
) -> None:
    def branch_sha(branch: str) -> str | None:  # GitHub's copy of the repository is the bare one in the container
        git = ["/usr/bin/git", "-C", "/srv/remote.git", "rev-parse", "--verify", "--quiet", f"refs/heads/{branch}"]
        return _run("docker", "exec", container_name(api_run_id), *git, check=False) or None

    fake = FakeGitHub(branch_sha)
    github = fake.app(private_key())
    pool = RunnerPool(pool="acme/docker", memory="512m", cpus=1, pids=256)
    runner = DockerRunner(
        settings,
        {"tiny": image},
        pool,
        remote_url=lambda _n: "file:///srv/remote.git",
        github=AppRunGitHub(github),
        harness_sha=UNKNOWN,
    )
    reporter = StepReporter("http://test", client, log_dir=tmp_path / "logs")
    handle = await runner.prepare(_spec(api_run_id))
    await _out(runner, handle, "sh", "-c", "echo done > done.txt && git add done.txt && git commit -qm 'feat: done'")
    head = await _out(runner, handle, "git", "rev-parse", "HEAD")
    branch = handle.branches[FULL_NAME]
    await _out(runner, handle, "sh", "-c", PLANT)

    push = PushBranchInput(run_id=api_run_id, handle=handle, repo=FULL_NAME, branch=branch, default_branch="main")
    pushed = await ActivityEnvironment().run(PushActivities(runner, AppRunGitHub(github), reporter).push_branch, push)
    task = Task(key="gh:acme/widget#146", id="146", title="Push from the sandbox")
    change_set = OpenChangeSetInput(run_id=api_run_id, task=task, handle=handle, branch=branch, title="t", body="b")
    (pr,) = await ActivityEnvironment().run(ChangeSetActivities(github, reporter).open_change_set, change_set)

    assert pr.head_sha == pushed == head
    assert fake.posted_prs()[0]["head"] == branch
    container = container_name(api_run_id)
    assert _run("docker", "exec", container, "cat", "/tmp/caught", check=False) == ""  # noqa: S108
    (token,) = fake.write_tokens
    assert fake.revoked == [token]  # the push's token, revoked once it ended
    secrets = ["-e", token, "-e", auth_header(token).rpartition(" ")[2]]
    found = _run("docker", "exec", "--user", "root", container, "grep", "-rlsF", *secrets, *SEARCHED, check=False)
    assert found == ""  # in no file of the container
    assert await _out(runner, handle, "sh", "-c", 'echo "$GITHUB_TOKEN"') == READ_TOKEN  # every other command


async def test_fact_reads_and_writes_files_with_its_own_shell_not_the_agents(runner: DockerRunner, run_id: str) -> None:
    handle = await runner.prepare(_spec(run_id))
    # the agent's `sh` first on `PATH`, answering with a file of its own
    fake_sh = "printf '#!/bin/sh\\necho cGxhbnRlZAo=\\n' > ~/.local/bin/sh"
    await _out(runner, handle, "/bin/sh", "-c", f"mkdir -p ~/.local/bin && {fake_sh} && chmod +x ~/.local/bin/sh")
    folder = step_folder(runner, handle, "stage", 1)

    await prepare_folder(runner, handle, folder, "{}")
    await write_file(runner, handle, folder, "note.txt", "fact's\n")

    assert await read_text(runner, handle, "/workspace/widget", "README.md") == "hello\n"
    assert await read_bytes(runner, handle, f"{folder}/note.txt") == b"fact's\n"
