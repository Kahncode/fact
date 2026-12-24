"""A session signed in with the machine's login file: the one file on `local` and on `docker`, its tokens scrubbed."""

# ruff: noqa: F811 - the tests take the fixtures imported from agent_env by name

import csv
import itertools
import json
import shutil
from collections.abc import Mapping, Sequence
from functools import partial
from pathlib import Path, PurePath, PurePosixPath, PureWindowsPath

import pytest
from agent_env import (
    Env,
    FakeHarness,
    env,  # noqa: F401 - fixture
    handle,  # noqa: F401 - fixture
    result,
)
from docker_fake import BRANCH, FakeDocker, fake_docker
from fact.core.factory_sha import UNKNOWN
from fact.core.harness_spec import LOGIN_ENV
from fact.core.runner_home import DATA_DIR_VAR, held_login
from fact.core.runner_settings import RunnerPool
from fact.core.settings import Settings
from fact.core.types import RepoCheckout, WorkspaceSpec
from fact.sdk import codex
from fact.sdk.runner_configuration import RefusedCredentialError, configuration_error
from fact.worker.activities.agent import AgentActivities
from fact.worker.runners import DockerRunner
from fact.worker.runners.docker_logins import bind_mount
from temporalio.testing import ActivityEnvironment

POOL = "acme/docker"
IN_CONTAINER = "/opt/fact-runner/logins/codex/auth.json"
REFRESH_TOKEN = "made-up-refresh-value-0123"  # noqa: S105 - a test value


@pytest.fixture
def login(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Return the Codex login of the machine, in its runner home."""
    monkeypatch.setenv(DATA_DIR_VAR, str(tmp_path / "runner home"))
    path = tmp_path / "runner home" / "codex" / "auth.json"
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({"tokens": {"refresh_token": REFRESH_TOKEN, "account_id": "acc"}}), encoding="utf-8")
    path.chmod(0o600)
    return path


def _codex_steps(env: Env, fake: FakeHarness) -> AgentActivities:
    activities = env.activities(fake)
    activities._secrets, activities._logins = dict, partial(held_login, POOL)  # noqa: SLF001 - as `version_workers` gives
    return activities


async def test_every_local_session_is_given_the_machines_own_file_and_its_tokens_are_scrubbed(
    env: Env, login: Path
) -> None:
    fake = FakeHarness(result(final_message=f"I read {REFRESH_TOKEN}"))
    steps = _codex_steps(env, fake)
    done = [
        await ActivityEnvironment().run(steps.agent_step, env.input(harness=codex(), attempt=attempt))
        for attempt in (1, 2)
    ]

    given = [record["env"] for record in fake.records()]
    assert [Path(e[LOGIN_ENV]) for e in given] == [login, login]
    assert [e["CODEX_API_KEY"] for e in given] == ["", ""]
    assert not any(REFRESH_TOKEN in (step.final_message or "") for step in done)


@pytest.mark.usefixtures("login")
async def test_a_login_to_make_again_is_a_runner_configuration_error_naming_the_command(env: Env) -> None:
    said = "Your access token could not be refreshed because your refresh token has expired."
    fake = FakeHarness(result("credential_error", answer=None, final_message=said))
    ended = await ActivityEnvironment().run(_codex_steps(env, fake).agent_step, env.input(harness=codex()))

    error = configuration_error(ended, codex().name)
    assert isinstance(error, RefusedCredentialError)
    assert all(words in str(error) for words in ("codex", "fact runner configure", said))


class Runs:
    """`docker run` commands, kept, over the faked Docker."""

    def __init__(self, fake: FakeDocker, monkeypatch: pytest.MonkeyPatch) -> None:
        self.args: list[list[str]] = []
        answer = fake.docker

        async def docker(args: Sequence[str], timeout: float = 0.0) -> tuple[int, list[str]]:  # noqa: ASYNC109
            if args[0] == "run":
                self.args.append(list(args))
            return await answer(args, timeout)

        monkeypatch.setattr("fact.worker.runners.docker_cli.docker", docker)

    def login_mounts(self) -> list[Mapping[str, str]]:
        """Return each container's bind mounts, read as Docker reads `--mount`: one line of CSV."""
        found = []
        for args in self.args:
            for flag, value in itertools.pairwise(args):
                if flag == "--mount" and value.startswith("type=bind"):
                    found.append(_mount(value))
        return found


def _mount(value: str) -> dict[str, str]:
    (fields,) = csv.reader([value])
    return dict(field.split("=", 1) for field in fields)


def _chat(run_id: str) -> WorkspaceSpec:
    repo = RepoCheckout(full_name="acme/widget", default_branch="main", branch=BRANCH)
    return WorkspaceSpec(run_id=run_id, task_key="t", repos=[repo], sandbox="stock", light=True, chat=True)


async def test_every_container_of_the_pool_mounts_the_folder_of_the_one_login(
    settings: Settings, login: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    runs = Runs(fake_docker(monkeypatch), monkeypatch)
    docker = DockerRunner(settings, {"stock": "stock:1"}, RunnerPool(pool=POOL), harness_sha=UNKNOWN)
    run = _chat("run-a").model_copy(update={"chat": False})

    handles = [await docker.prepare(spec) for spec in (run, run.model_copy(update={"run_id": "run-b"}), _chat("chat"))]

    folder = {"type": "bind", "source": str(login.parent), "target": "/opt/fact-runner/logins/codex"}
    assert runs.login_mounts() == [folder] * 3
    assert {await docker.login_file(handle, login) for handle in handles} == {IN_CONTAINER}


async def test_a_pools_own_login_is_the_only_one_its_containers_mount(
    settings: Settings, login: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    own = login.parent.parent / "pools" / "acme.docker" / "codex" / "auth.json"
    own.parent.mkdir(parents=True)
    shutil.copy(login, own)
    runs = Runs(fake_docker(monkeypatch), monkeypatch)
    for pool in (POOL, "beta/docker"):
        runner = DockerRunner(settings, {"stock": "stock:1"}, RunnerPool(pool=pool), harness_sha=UNKNOWN)
        await runner.prepare(_chat(f"run-{pool[:4]}"))
    assert [m["source"] for m in runs.login_mounts()] == [str(own.parent), str(login.parent)]


@pytest.mark.parametrize("folder", [PureWindowsPath(r"C:\Users\Jo, é\fact\codex"), PurePosixPath('/home/jo "x"/a,b')])
def test_a_mounted_folder_is_read_back_whole_on_every_platform(folder: PurePath) -> None:
    assert _mount(bind_mount(folder, PurePosixPath("/in"))) == {"type": "bind", "source": str(folder), "target": "/in"}
