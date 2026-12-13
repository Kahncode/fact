"""fact's own commands in a DockerRunner container, out of the agent's reach: the push, the PR step and its file reads."""

# ruff: noqa: F811 - the tests take the fixtures imported from docker_runner_fixtures by name
from collections.abc import AsyncIterator
from pathlib import Path

import httpx
import pytest
from change_set_github import READ_TOKEN, AppRunGitHub, FakeGitHub, private_key
from docker_env import needs_docker
from docker_runner_fixtures import FULL_NAME, _out, _run, _spec, fake_app, image, run_id, runner  # noqa: F401 - fixtures
from fact.core.change_set_inputs import OpenChangeSetInput
from fact.core.factory_sha import UNKNOWN
from fact.core.git_inputs import PushBranchInput
from fact.core.runner_settings import RunnerPool
from fact.core.settings import Settings
from fact.core.types import Task
from fact.worker.activities.change_set import ChangeSetActivities
from fact.worker.activities.push import PushActivities
from fact.worker.git_token import auth_header
from fact.worker.harness_files import read_bytes
from fact.worker.reporting import StepReporter
from fact.worker.runners import DockerRunner
from fact.worker.runners.docker_cli import container_name, volume_name
from fact.worker.step_protocol import prepare_folder, step_folder, write_file
from fact.worker.workspace_read import read_text
from temporalio.testing import ActivityEnvironment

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
