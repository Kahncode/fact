"""
What a writing step changed in git, recorded by its end checkpoint as its `changes.json` (`fact.worker.step_changes`).

`LocalRunner` against a local bare remote: whatever tool or command made a change, git sees it, and only what the
step's own commits changed since its start counts, its `wip:` commit included, never an earlier step's.
"""

import json
import shutil
import subprocess
from http import HTTPStatus
from pathlib import Path

import httpx
import pytest
from agent_env import DONE, Env, FakeHarness, result
from fact.core.git_inputs import BranchHeadsInput, CheckpointInput, CheckpointResult, StepChangesInput
from fact.core.settings import Settings
from fact.core.types import RepoCheckout, WorkspaceHandle, WorkspaceSpec
from fact.worker.activities.push import PushActivities
from fact.worker.activities.workspace import WorkspaceActivities
from fact.worker.reporting import StepReporter
from fact.worker.runners import LocalRunner
from temporalio.testing import ActivityEnvironment

HOME = "acme/widget"
BRANCH = "fact/gh-972"
AUTHOR = ["-c", "user.name=t", "-c", "user.email=t@example.com"]
WIP = "wip: implement #1 ended failed_error, uncommitted work"


def _git(*args: str, cwd: Path) -> str:
    done = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=False)  # noqa: S603, S607
    assert done.returncode == 0, done.stderr
    return done.stdout.strip()


def _commit(clone: Path, name: str, text: str) -> None:
    (clone / name).write_text(text, encoding="utf-8")
    _git("add", ".", cwd=clone)
    _git(*AUTHOR, "commit", "-m", f"edit {name}", cwd=clone)


@pytest.fixture
def remote(tmp_path: Path) -> Path:
    """Return a bare remote whose `main` holds a README and the prompt the agent step renders."""
    bare, seed = tmp_path / "widget.git", tmp_path / "seed"
    _git("init", "--bare", "-b", "main", str(bare), cwd=tmp_path)
    _git("clone", str(bare), str(seed), cwd=tmp_path)
    (seed / ".fact" / "prompts").mkdir(parents=True)
    (seed / ".fact" / "prompts" / "implement.md").write_text("Implement it\n$context", encoding="utf-8")
    _commit(seed, "README.md", "hello\nworld\n")
    _git("push", "origin", "HEAD:main", cwd=seed)
    return bare


@pytest.fixture
def runner(settings: Settings, remote: Path) -> LocalRunner:
    return LocalRunner(settings, remote_url=lambda _name: remote.as_uri())


@pytest.fixture
def reporter(client: httpx.AsyncClient, tmp_path: Path) -> StepReporter:
    return StepReporter("http://test", client, log_dir=tmp_path / "logs")


@pytest.fixture
def repos() -> list[RepoCheckout]:
    return [RepoCheckout(full_name=HOME, default_branch="main", branch=BRANCH)]


@pytest.fixture
async def handle(
    runner: LocalRunner, reporter: StepReporter, run_id: str, repos: list[RepoCheckout]
) -> WorkspaceHandle:
    spec = WorkspaceSpec(run_id=run_id, task_key="gh:acme/widget#972", repos=repos)
    return await ActivityEnvironment().run(WorkspaceActivities(runner, reporter).prepare_workspace, spec)


async def _start(runner: LocalRunner, reporter: StepReporter, handle: WorkspaceHandle) -> dict[str, str]:
    """Each clone's head as the step starts (`branch_heads`)."""
    spec = BranchHeadsInput(handle=handle)
    return await ActivityEnvironment().run(PushActivities(runner, None, reporter).branch_heads, spec)


async def _end(  # noqa: PLR0913, PLR0917 - the activity's input, spelled out
    runner: LocalRunner,
    reporter: StepReporter,
    handle: WorkspaceHandle,
    repos: list[RepoCheckout],
    since: dict[str, str],
    wip: str = "",
) -> CheckpointResult:
    """Run the step's end checkpoint, asking it to record what it changed since `since`."""
    changes = StepChangesInput(stage_id="implement", attempt=1, since=since)
    spec = CheckpointInput(run_id=handle.run_id, handle=handle, repos=repos, wip=wip, changes=changes)
    return await ActivityEnvironment().run(PushActivities(runner, None, reporter).checkpoint, spec)


async def _files(client: httpx.AsyncClient, key: str) -> dict[str, dict]:
    response = await client.get(f"/api/v1/artifacts/{key}")
    assert response.status_code == HTTPStatus.OK
    return {f["path"]: f for f in json.loads(response.content)["files"]}


@pytest.mark.skipif(shutil.which("sed") is None, reason="needs sed on PATH")
async def test_a_file_changed_only_through_a_shell_command_is_listed_with_its_diff(  # noqa: PLR0913, PLR0917
    runner: LocalRunner,
    reporter: StepReporter,
    client: httpx.AsyncClient,
    tmp_path: Path,
    handle: WorkspaceHandle,
    repos: list[RepoCheckout],
) -> None:
    clone = Path(handle.repos[HOME])
    since = await _start(runner, reporter, handle)
    # the session edits through Bash alone, no Edit or Write call, and commits
    readme = (clone / "README.md").as_posix()
    commit = ["git", "-C", clone.as_posix(), *AUTHOR, "commit", "-am", "say bye"]
    fake = FakeHarness(result=result(answer=DONE), commands=[["sed", "-i", "s/hello/bye/", readme], commit])
    session = Env(client, tmp_path, handle)
    step = await ActivityEnvironment().run(session.activities(fake).agent_step, session.input())
    assert step.outcome == "passed"

    ended = await _end(runner, reporter, handle, repos, since)

    assert ended.changes is not None
    key = f"runs/{handle.run_id}/implement/1/changes.json"
    assert ended.changes.model_dump() == {"files_changed": 1, "lines_added": 1, "lines_removed": 1, "ref": key}
    readme_change = (await _files(client, key))["README.md"]
    assert (readme_change["repo"], readme_change["status"]) == (HOME, "M")
    assert (readme_change["added"], readme_change["removed"]) == (1, 1)
    assert "-hello" in readme_change["diff"]
    assert "+bye" in readme_change["diff"]


async def test_the_change_covers_the_step_s_commits_and_wip_commit_never_an_earlier_step_s(
    runner: LocalRunner,
    reporter: StepReporter,
    client: httpx.AsyncClient,
    handle: WorkspaceHandle,
    repos: list[RepoCheckout],
) -> None:
    clone = Path(handle.repos[HOME])
    _commit(clone, "earlier.txt", "an earlier step's\n")  # before the step starts
    since = await _start(runner, reporter, handle)
    _commit(clone, "committed.txt", "one\ntwo\n")  # the step's own commit
    (clone / "README.md").write_text("hello\n", encoding="utf-8")  # left uncommitted: its WIP commit takes it

    ended = await _end(runner, reporter, handle, repos, since, wip=WIP)

    assert _git("log", "-1", "--format=%s", cwd=clone) == WIP
    assert ended.changes is not None
    files = await _files(client, ended.changes.ref)
    assert {path: (f["status"], f["added"], f["removed"]) for path, f in files.items()} == {
        "committed.txt": ("A", 2, 0),
        "README.md": ("M", 0, 1),
    }
    assert (ended.changes.files_changed, ended.changes.lines_added, ended.changes.lines_removed) == (2, 2, 1)


async def test_a_step_that_changed_nothing_records_no_changes(
    runner: LocalRunner,
    reporter: StepReporter,
    client: httpx.AsyncClient,
    handle: WorkspaceHandle,
    repos: list[RepoCheckout],
) -> None:
    clone = Path(handle.repos[HOME])
    _commit(clone, "earlier.txt", "an earlier step's\n")
    since = await _start(runner, reporter, handle)

    ended = await _end(runner, reporter, handle, repos, since)

    assert ended.changes is None
    response = await client.get(f"/api/v1/artifacts/runs/{handle.run_id}/implement/1/changes.json")
    assert response.status_code == HTTPStatus.NOT_FOUND
