"""A runner that starts removes the session folders of chats whose run ended, on its disk and in shared containers."""

import json
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest
from docker_fake import BRANCH, FakeDocker, fake_docker
from fact.core.light_sandbox import LABEL_LIGHT, SESSION_MARKER
from fact.core.settings import Settings
from fact.core.types import RepoCheckout, WorkspaceSpec
from fact.worker.light_sessions import LightSessions, RunEnds, held_runs
from fact.worker.runner_pools import SLOTS_SUBDIR
from fact.worker.runners import LocalRunner, docker_light
from fact.worker.runners.docker_cli import SH

OPEN = "run-open"  # a slot of this machine holds it; Temporal unreachable, so it counts as open


def _git(*args: str, cwd: Path) -> None:
    subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=True)  # noqa: S603, S607


@pytest.fixture
def remote(tmp_path: Path) -> Path:
    bare, seed = tmp_path / "remote.git", tmp_path / "seed"
    _git("init", "--bare", "-b", "main", str(bare), cwd=tmp_path)
    _git("clone", str(bare), str(seed), cwd=tmp_path)
    (seed / "README.md").write_text("hello\n", encoding="utf-8")
    _git("add", ".", cwd=seed)
    _git("-c", "user.name=p", "-c", "user.email=p@example.com", "commit", "-m", "init", cwd=seed)
    _git("push", "origin", "HEAD:main", cwd=seed)
    return bare


def _hold(settings: Settings, run_id: str) -> None:
    path = settings.data_dir / SLOTS_SUBDIR / "gen-acme.local.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({run_id: f"wf-{run_id}"}), encoding="utf-8")


def _spec(run_id: str, *, chat: bool) -> WorkspaceSpec:
    repo = RepoCheckout(full_name="acme/widget", default_branch="main", branch=BRANCH)
    return WorkspaceSpec(run_id=run_id, task_key="fact:acme/plan-1", repos=[repo], light=True, chat=chat, shallow=True)


async def test_a_starting_runner_removes_the_folders_of_ended_chats_on_its_disk(
    settings: Settings, remote: Path
) -> None:
    runner = LocalRunner(settings, remote_url=lambda _name: remote.as_uri())
    await runner.prepare(_spec("run-ended", chat=True))  # its runner crashed before the teardown
    still = await runner.prepare(_spec(OPEN, chat=True))
    onboarding = await runner.prepare(_spec("run-onboard", chat=False))  # not a chat: left for a person
    _hold(settings, OPEN)

    removed = await LightSessions(settings, SimpleNamespace(docker=[]), []).sweep()  # type: ignore[arg-type]

    assert removed == ["run-ended"]
    left = {p.name: (p / SESSION_MARKER).is_file() for p in settings.workspaces_dir.iterdir() if p.is_dir()}
    assert left == {Path(still.root).name: True, Path(onboarding.root).name: False}  # `run-ended` gone


async def test_a_starting_runner_removes_the_folders_of_ended_chats_in_its_shared_containers(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    docker: FakeDocker = fake_docker(monkeypatch)
    await docker.docker(["run", "--label", f"{LABEL_LIGHT}=acme/docker", "--name", "fact-light-acme.docker-1"])
    container = docker.containers["fact-light-acme.docker-1"]
    container.folders = {"/workspace/run-ended", f"/workspace/{OPEN}"}
    container.state = "exited"  # the machine restarted
    _hold(settings, OPEN)
    ended = RunEnds(held_runs(settings), [])

    removed = await docker_light.sweep(settings.workspaces_dir, ["acme/docker"], ended)

    assert removed == ["run-ended"]
    assert docker.folders("fact-light-acme.docker-1") == {f"/workspace/{OPEN}"}
    assert any(e.argv[:2] == [SH, "-c"] and e.argv[3] == "/workspace/run-ended" for e in docker.execs)
