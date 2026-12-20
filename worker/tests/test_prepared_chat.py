# ruff: noqa: ASYNC240 - the test reads the files the activities wrote
"""
A chat's workspace prepared while the person types (`fact.worker.activities.prepared`), on a `local` runner.

The first message's run, under the same run id, takes it as it is, its clone put on the task's branch; one no run took
is removed by its discard, and by a runner that starts.
"""

import json
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest
from fact.core.prepared_sessions import PREPARED_BRANCH
from fact.core.settings import Settings
from fact.core.types import RepoCheckout, WorkspaceSpec
from fact.worker.activities.agent import AgentActivities
from fact.worker.activities.prepared import PreparedActivities, adopt
from fact.worker.light_sessions import LightSessions
from fact.worker.runner_pools import SLOTS_SUBDIR
from fact.worker.runners import LocalRunner

RUN = "run-prepared"
BRANCH = "fact/fact-acme-plan-1"


def _git(*args: str, cwd: Path) -> str:
    done = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=True)  # noqa: S603, S607
    return done.stdout.strip()


@pytest.fixture
def remote(tmp_path: Path) -> Path:
    bare, seed = tmp_path / "remote é.git", tmp_path / "seed"
    _git("init", "--bare", "-b", "main", str(bare), cwd=tmp_path)
    _git("clone", str(bare), str(seed), cwd=tmp_path)
    (seed / "README.md").write_text("hello\n", encoding="utf-8")
    _git("add", ".", cwd=seed)
    _git("-c", "user.name=p", "-c", "user.email=p@example.com", "commit", "-m", "init", cwd=seed)
    _git("push", "origin", "HEAD:main", cwd=seed)
    return bare


@pytest.fixture
def runner(settings: Settings, remote: Path) -> LocalRunner:
    return LocalRunner(settings, remote_url=lambda _name: remote.as_uri())


def _spec(branch: str) -> WorkspaceSpec:
    repo = RepoCheckout(full_name="acme/widget", default_branch="main", branch=branch)
    return WorkspaceSpec(run_id=RUN, task_key="fact:acme/plan-1", repos=[repo], light=True, chat=True, shallow=True)


def _activities(runner: LocalRunner, settings: Settings) -> PreparedActivities:
    agent = AgentActivities(None, runner)  # type: ignore[arg-type] - no agent step runs here
    return PreparedActivities(runner, settings, agent, dict)


async def test_the_first_messages_run_takes_the_prepared_workspace_on_its_task_branch(
    runner: LocalRunner, settings: Settings
) -> None:
    prepared = await _activities(runner, settings).prepare_chat(_spec(PREPARED_BRANCH))
    clone = Path(prepared.repos["acme/widget"])
    (clone / "kept.txt").write_text("the prepared clone, not a new one\n", encoding="utf-8")

    spec = _spec(BRANCH)
    handle = await adopt(runner, spec, await runner.prepare(spec))  # the run's `prepare_workspace`

    assert handle.branches == {"acme/widget": BRANCH}
    assert Path(handle.repos["acme/widget"]) == clone
    assert (clone / "kept.txt").is_file()
    assert _git("branch", "--format=%(refname:short)", cwd=clone) == BRANCH  # the placeholder is gone
    assert "fact:acme/plan-1" in (Path(handle.root) / "WORKSPACE.md").read_text(encoding="utf-8")


async def test_a_prepared_workspace_no_run_took_is_removed_and_one_a_run_holds_is_kept(
    runner: LocalRunner, settings: Settings
) -> None:
    activities = _activities(runner, settings)
    handle = await activities.prepare_chat(_spec(PREPARED_BRANCH))
    slots = settings.data_dir / SLOTS_SUBDIR / "gen-acme.local.json"
    slots.parent.mkdir(parents=True, exist_ok=True)
    slots.write_text(json.dumps({RUN: f"wf-{RUN}"}), encoding="utf-8")  # the first message's run took it

    assert not await activities.discard_prepared(handle)
    assert Path(handle.root).is_dir()
    slots.unlink()  # its run ended, or ran on another machine
    assert await activities.discard_prepared(handle)
    assert not Path(handle.root).exists()


async def test_a_runner_that_starts_removes_a_prepared_workspace(runner: LocalRunner, settings: Settings) -> None:
    handle = await _activities(runner, settings).prepare_chat(_spec(PREPARED_BRANCH))

    removed = await LightSessions(settings, SimpleNamespace(docker=[]), []).sweep()  # type: ignore[arg-type]

    assert removed == [RUN]
    assert not Path(handle.root).exists()
