"""What a machine answers a run (`has_secret`, `can_use_harness`), and how a harness signs in there."""

import os
from collections.abc import AsyncIterator, Mapping
from functools import partial
from pathlib import Path
from typing import Any

import pytest
from fact.core.harness_spec import Harness
from fact.core.runner_home import DATA_DIR_VAR, held_login
from fact.core.settings import CONFIG_VAR, Settings
from fact.core.step_inputs import CanUseHarnessInput, HasSecretInput
from fact.core.types import WorkspaceHandle
from fact.sdk import claude_code, codex, harness, secret
from fact.worker.activities.machine import MachineActivities
from fact.worker.runners import LocalRunner
from fact.worker.runners.base import ExecExit, RunnerCapabilities
from fact.worker.secrets import fill, runner_secrets
from temporalio.testing import ActivityEnvironment

TOKEN, KEY = {"CLAUDE_CODE_OAUTH_TOKEN": "t"}, {"ANTHROPIC_API_KEY": "k"}
CODEX_KEY = {"CODEX_API_KEY": "c"}


@pytest.fixture
def handle(tmp_path: Path) -> WorkspaceHandle:
    return WorkspaceHandle(run_id="r1", root=str(tmp_path), task_queue="runner", repos={})


async def test_a_secret_is_held_when_the_pools_env_file_sets_it_and_not_when_nothing_does(
    tmp_path: Path, handle: WorkspaceHandle, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "home" / "pools").mkdir(parents=True)
    (tmp_path / "home" / "pools" / "acme.docker.env").write_text("POOL_KEY_FOR_THIS_TEST=v\n", encoding="utf-8")
    monkeypatch.setenv(CONFIG_VAR, str(tmp_path / "home" / "fact.yaml"))
    runner = LocalRunner(settings)

    async def held(name: str, pool: str) -> bool:
        activities = MachineActivities(runner, partial(runner_secrets, pool))
        return await ActivityEnvironment().run(
            activities.has_secret, HasSecretInput(run_id="r1", handle=handle, name=name)
        )

    assert await held("POOL_KEY_FOR_THIS_TEST", "acme/docker") is True
    assert await held("POOL_KEY_FOR_THIS_TEST", "acme/other") is False  # another pool's file
    assert await held("NOWHERE_KEY_FOR_THIS_TEST", "acme/docker") is False


class Container:
    """A `docker` runner whose image has `installed` alone: what the lookup in the sandbox asks of it."""

    fact_sh = "/bin/sh"

    def __init__(self, installed: str) -> None:
        self._installed = installed

    def capabilities(self) -> RunnerCapabilities:
        return RunnerCapabilities(name="docker", isolation="container")

    async def exec(self, _handle: WorkspaceHandle, argv: list[str], **_: Any) -> AsyncIterator[ExecExit]:  # noqa: ANN401
        yield ExecExit(0 if argv[-1] == self._installed else 127)


@pytest.mark.parametrize("sandbox", ["local", "docker"])
@pytest.mark.parametrize(
    ("asked", "secrets", "usable"),
    [
        (claude_code(), TOKEN, True),
        (claude_code(), KEY, True),
        (claude_code(), CODEX_KEY, False),  # no sign-in
        (codex(), CODEX_KEY, False),  # no CLI
        (harness(command=["claude", "--fact"], env={"K": secret("MINE")}), {"MINE": "m"}, True),
        (harness(command=["claude", "--fact"], env={"K": secret("MINE")}), {}, False),
    ],
)
async def test_a_harness_is_usable_with_its_cli_and_a_sign_in(  # noqa: PLR0913, PLR0917 - the table and its machine
    sandbox: str,
    asked: Harness,
    secrets: Mapping[str, str],
    usable: bool,  # noqa: FBT001
    handle: WorkspaceHandle,
    tmp_path: Path,
    settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    programs = tmp_path / "bin"
    programs.mkdir()
    cli = programs / ("claude.cmd" if os.name == "nt" else "claude")
    cli.write_text("", encoding="utf-8")
    cli.chmod(0o755)
    monkeypatch.setenv("PATH", str(programs))
    runner: Any = LocalRunner(settings) if sandbox == "local" else Container("claude")
    activities = MachineActivities(runner, lambda: secrets, lambda _login: None)

    spec = CanUseHarnessInput(run_id="r1", handle=handle, harness=asked)
    assert await ActivityEnvironment().run(activities.can_use_harness, spec) is usable


@pytest.mark.parametrize(
    ("value", "secrets", "login", "env", "scrubbed"),
    [
        (claude_code(), KEY, False, {"CLAUDE_CODE_OAUTH_TOKEN": "", **KEY}, KEY),
        (claude_code(), TOKEN | KEY, False, {**TOKEN, "ANTHROPIC_API_KEY": ""}, TOKEN),  # the subscription first
        (codex(), CODEX_KEY, False, CODEX_KEY, CODEX_KEY),
        (codex(), CODEX_KEY, True, {"CODEX_API_KEY": ""}, {}),  # its login file
        (
            claude_code(env={"ANTHROPIC_AUTH_TOKEN": secret("ZAI")}),  # another endpoint's alone
            {"ZAI": "z"} | TOKEN,
            False,
            {"ANTHROPIC_AUTH_TOKEN": "z", "CLAUDE_CODE_OAUTH_TOKEN": "", "ANTHROPIC_API_KEY": ""},
            {"ZAI": "z"},
        ),
    ],
)
def test_a_session_signs_in_with_the_first_way_the_machine_holds_and_no_other(
    value: Harness,
    secrets: Mapping[str, str],
    login: bool,  # noqa: FBT001
    env: Mapping[str, str],
    scrubbed: Mapping[str, str],
) -> None:
    assert fill(value, secrets, lambda file: Path(file) if login else None) == (env, scrubbed)


def test_a_login_file_is_the_machines_or_one_pools_own(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(DATA_DIR_VAR, str(tmp_path))
    own = tmp_path / "pools" / "acme.docker" / "codex" / "auth.json"
    own.parent.mkdir(parents=True)
    own.write_text("{}", encoding="utf-8")
    assert [held_login(pool, "codex/auth.json") for pool in ("acme/docker", "beta/box", None)] == [own, None, None]

    (tmp_path / "codex").mkdir()
    shared = tmp_path / "codex" / "auth.json"
    shared.write_text("{}", encoding="utf-8")
    assert [held_login(pool, "codex/auth.json") for pool in ("acme/docker", "beta/box")] == [own, shared]
