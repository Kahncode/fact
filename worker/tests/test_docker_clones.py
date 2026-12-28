"""A run's clones prepared by DockerRunner in its container (Docker faked): from the task branch when pushed, else the default."""

from pathlib import PurePosixPath

import pytest
import structlog
from docker_fake import Container, FakeDocker, fake_docker, git_args
from fact.core.runner_settings import RunnerPool
from fact.core.settings import Settings
from fact.core.types import RepoCheckout, WorkspaceSpec
from fact.worker.runners import DockerRunner, RunnerError
from fact.worker.runners.docker_cache import ContainerCache
from fact.worker.runners.docker_cli import container_name as run_container

BRANCH = "fact/task-146"


class Remote(FakeDocker):
    """FakeDocker's containers cloning a remote with `branches` on it, whose `rev-parse` exits `exit` when set."""

    def __init__(self, branches: set[str] = frozenset(), exit: int = 0, output: list[str] | None = None) -> None:  # noqa: A002
        super().__init__()
        self.branches = set(branches)
        self.exit = exit
        self.output = output or []

    def _run(self, found: Container, container: str, argv: list[str]) -> tuple[int, list[str]]:
        if git_args(argv)[:1] == ["clone"]:  # what the clone finds on its remote
            found.remote = set(self.branches)
        if git_args(argv)[:2] == ["rev-parse", "--verify"] and self.exit:
            return self.exit, self.output
        return super()._run(found, container, argv)


def _spec(run_id: str) -> WorkspaceSpec:
    repo = RepoCheckout(full_name="acme/widget", default_branch="main", branch=BRANCH, role="library")
    return WorkspaceSpec(run_id=run_id, task_key="gh:acme/widget#146", repos=[repo], sandbox="tiny")


async def _prepare(fake: FakeDocker, settings: Settings, run_id: str) -> Container:
    """Prepare a run's full clone in the fake container; return it."""
    runner = DockerRunner(settings, {"tiny": "fact-test/tiny"}, RunnerPool(pool="acme/docker"))
    await runner.prepare(_spec(run_id))
    assert fake.made == [run_container(run_id)]
    return fake.containers[run_container(run_id)]


def _warnings(logs: list[dict[str, object]]) -> list[object]:
    return [e["event"] for e in logs if e["event"] == "container_command_failed"]


async def test_a_new_task_s_branch_is_checked_out_from_the_default_one_with_no_failed_command(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake = fake_docker(monkeypatch, Remote())

    with structlog.testing.capture_logs() as logs:
        container = await _prepare(fake, settings, "run-new")

    assert container.checkouts == ["origin/main"]
    assert _warnings(logs) == []


async def test_a_task_branch_pushed_to_the_remote_is_resumed(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake = fake_docker(monkeypatch, Remote({f"refs/remotes/origin/{BRANCH}"}))

    with structlog.testing.capture_logs() as logs:
        container = await _prepare(fake, settings, "run-old")

    assert container.checkouts == [f"origin/{BRANCH}"]
    assert _warnings(logs) == []


@pytest.mark.parametrize(
    ("code", "output"),
    [
        (128, ["fatal: not a git repository"]),  # git's own failure
        # the answer's code with output: `docker exec` on a container that is gone
        (1, ["Error response from daemon: No such container"]),
    ],
)
async def test_a_git_failure_other_than_no_branch_fails_the_prepare_naming_its_output(
    settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
    code: int,
    output: list[str],
) -> None:
    fake = fake_docker(monkeypatch, Remote(exit=code, output=output))

    with (
        structlog.testing.capture_logs() as logs,
        pytest.raises(RunnerError, match=rf"^git rev-parse --verify .*failed \({code}\) in .*{output[0]}"),
    ):
        await _prepare(fake, settings, "run-broken")

    [failed] = [e for e in logs if e["event"] == "container_command_failed"]  # a real failure is still logged
    assert failed["argv"][:3] == ["git", "rev-parse", "--verify"]


class Unreachable(FakeDocker):
    """FakeDocker whose commands all fail, as a fetch does when GitHub is unreachable."""

    def _run(self, found: Container, container: str, argv: list[str]) -> tuple[int, list[str]]:  # noqa: ARG002
        return 128, ["fatal: unable to access"]


async def test_a_failed_network_command_of_the_cache_is_named_without_the_credential_helper(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake = fake_docker(monkeypatch, Unreachable())
    fake.containers["cache"] = Container(label="")

    async def token_env() -> dict[str, str]:
        return {}

    cache = ContainerCache("cache", token_env)
    with pytest.raises(RunnerError, match=r"^git fetch origin failed \(128\) in cache: fatal: unable to access$"):
        await cache.git(["fetch", "origin"], PurePosixPath("/repos"), network=True)
