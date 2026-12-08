"""
Which `fact-harness` an agent step runs.

In fact's own repository the clone's own, unless a merge left it conflicted; elsewhere the runner's installed one (a
`docker` runner's harness volume) when it has one, else `uvx`.
"""

# ruff: noqa: F811, SLF001, ASYNC221 - fixtures from agent_env; the command choice is the private seam; git sets up
import subprocess
from pathlib import Path

import pytest
from agent_env import (
    HOME,
    Env,
    FakeHarness,
    env,  # noqa: F401 - fixture
    handle,  # noqa: F401 - fixture
)
from fact.core.settings import Settings
from fact.core.types import WorkspaceHandle
from fact.worker.activities import agent
from fact.worker.runners import LocalRunner

PROJECT = f"fact: '*'\nrepositories:\n  - full_name: {HOME}\n    role: factory\n"
SHA = "a" * 40
INSTALLED = "/opt/fact-runner/harness/bin/fact-harness"


class InstalledHarness(LocalRunner):
    """A runner holding `fact-harness` of the factory SHA installed ahead, as a `docker` runner's harness volume."""

    async def fact_harness(self, handle: WorkspaceHandle, sha: str) -> str | None:  # noqa: ARG002
        return INSTALLED if sha == SHA else None


@pytest.fixture
def installed(env: Env, monkeypatch: pytest.MonkeyPatch) -> Env:
    monkeypatch.setattr(agent, "factory_sha", lambda: SHA)
    env.runner = InstalledHarness(Settings())
    return env


def git(*args: str, cwd: Path) -> None:
    subprocess.run(  # noqa: S603
        ["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args],  # noqa: S607
        cwd=cwd,
        capture_output=True,
        check=True,
    )


def commit(clone: Path, text: str, message: str) -> None:
    (clone / "harness.py").write_text(text, encoding="utf-8")
    git("add", ".", cwd=clone)
    git("commit", "-m", message, cwd=clone)


def factory_clone(env: Env) -> Path:
    clone = Path(env.handle.repos[HOME])
    (clone / ".fact" / "project.yaml").write_text(PROJECT, encoding="utf-8")
    git("init", "-b", "main", cwd=clone)
    commit(clone, "base\n", "base")
    return clone


async def command(env: Env) -> list[str]:
    activities = env.activities(FakeHarness(), own_command=True)
    return await activities._fact_harness(env.input())


async def test_fact_s_own_clone_runs_its_own_harness(env: Env) -> None:
    clone = factory_clone(env)
    assert (await command(env))[:4] == ["uv", "run", "--project", str(clone)]


async def test_a_clone_stopped_on_merge_conflicts_runs_the_factory_s_harness(env: Env) -> None:
    clone = factory_clone(env)
    git("checkout", "-b", "task", cwd=clone)
    commit(clone, "task\n", "task")
    git("checkout", "main", cwd=clone)
    commit(clone, "main\n", "main")
    git("checkout", "task", cwd=clone)
    stopped = subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@example.com", "merge", "main"],  # noqa: S607
        cwd=clone,
        capture_output=True,
        check=False,
    )
    assert b"CONFLICT" in stopped.stdout
    assert (await command(env))[0] == "uvx"


async def test_a_runner_with_the_harness_installed_runs_it_by_its_path(installed: Env) -> None:
    assert await command(installed) == [INSTALLED, "claude-code"]


async def test_fact_s_own_clone_runs_its_own_harness_even_with_one_installed(installed: Env) -> None:
    clone = factory_clone(installed)
    assert (await command(installed))[:4] == ["uv", "run", "--project", str(clone)]


async def test_without_an_installed_harness_it_runs_through_uvx_at_the_factory_sha(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(agent, "factory_sha", lambda: SHA)
    argv = await command(env)
    assert argv[0] == "uvx"
    assert f"@{SHA}#subdirectory=harness" in argv[4]
