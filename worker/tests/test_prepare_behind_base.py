"""`prepare_workspace` names each resumed branch's remote head, and those lacking the base's head, for the run to merge it."""

import subprocess
from pathlib import Path

import httpx
import pytest
from fact.core.settings import Settings
from fact.core.types import RepoCheckout, WorkspaceSpec
from fact.worker.activities.workspace import WorkspaceActivities
from fact.worker.reporting import StepReporter
from fact.worker.runners import LocalRunner
from temporalio.testing import ActivityEnvironment

FULL_NAME = "acme/widget"
BRANCH = "fact/gh-111"


def _git(*args: str, cwd: Path) -> None:
    result = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=False)  # noqa: S603, S607
    assert result.returncode == 0, result.stderr


def _rev(cwd: Path, ref: str) -> str:
    argv = ["git", "rev-parse", ref]
    result = subprocess.run(argv, cwd=cwd, capture_output=True, text=True, check=False)  # noqa: S603
    return result.stdout.strip()


def _commit(seed: Path, name: str, ref: str) -> None:
    (seed / name).write_text(f"{name}\n", encoding="utf-8")
    _git("add", ".", cwd=seed)
    _git("commit", "-m", f"add {name}", cwd=seed)
    _git("push", "origin", f"HEAD:{ref}", cwd=seed)


@pytest.mark.parametrize(
    "case",
    [
        (False, True, []),  # a new branch starts at the base
        (True, False, []),  # a resumed branch the base has not moved past
        (True, True, [FULL_NAME]),  # a resumed branch the base moved past: the run merges it once set up
    ],
)
async def test_prepare_names_a_resumed_branch_the_base_moved_past(
    settings: Settings, client: httpx.AsyncClient, tmp_path: Path, case: tuple[bool, bool, list[str]]
) -> None:
    pushed, main_moved, behind = case
    bare, seed = tmp_path / "remote.git", tmp_path / "seed"
    _git("init", "--bare", "-b", "main", str(bare), cwd=tmp_path)
    _git("clone", str(bare), str(seed), cwd=tmp_path)
    _git("config", "user.name", "seed", cwd=seed)
    _git("config", "user.email", "seed@example.com", cwd=seed)
    _commit(seed, "README.md", "main")
    if pushed:
        _commit(seed, "work.md", BRANCH)
        _git("reset", "--hard", "origin/main", cwd=seed)
    if main_moved:
        _commit(seed, "fix.md", "main")
    runner = LocalRunner(settings, remote_url=lambda _n: bare.as_uri())
    reporter = StepReporter("http://test", client, log_dir=tmp_path / "logs")
    spec = WorkspaceSpec(
        run_id="run-behind",
        task_key="gh:acme/widget#111",
        repos=[RepoCheckout(full_name=FULL_NAME, default_branch="main", branch=BRANCH)],
    )

    handle = await ActivityEnvironment().run(WorkspaceActivities(runner, reporter).prepare_workspace, spec)

    assert handle.behind_base == behind
    remote = _rev(bare, f"refs/heads/{BRANCH}")
    heads = {name: (h.branch, h.sha, h.author) for name, h in handle.remote_heads.items()}
    assert heads == ({FULL_NAME: (BRANCH, remote, "seed")} if pushed else {})  # the run's starting point, or none
