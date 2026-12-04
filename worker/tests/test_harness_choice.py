"""Which `fact-harness` an agent step runs in fact's own repository: the clone's own, unless a merge left it conflicted."""

# ruff: noqa: F811, SLF001, ASYNC221 - fixtures from agent_env; the command choice is the private seam; git sets up
import subprocess
from pathlib import Path

from agent_env import (
    HOME,
    Env,
    FakeHarness,
    env,  # noqa: F401 - fixture
    handle,  # noqa: F401 - fixture
)

PROJECT = f"fact: '*'\nrepositories:\n  - full_name: {HOME}\n    role: factory\n"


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
