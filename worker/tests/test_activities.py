"""prepare_workspace and shell_step against a local bare repo and the real API app."""

import subprocess
import sys
from collections.abc import AsyncIterator, Sequence
from pathlib import Path

import pytest
from fact.core.activity_inputs import CheckResult
from fact.core.fact_check import check_command
from fact.core.git_inputs import FactDirChangedInput, WorkspaceChangedInput
from fact.core.settings import Settings
from fact.core.types import RepoCheckout, WorkspaceHandle, WorkspaceSpec
from fact.sdk.failures import failure_context
from fact.worker.activities.push import PushActivities
from fact.worker.activities.shell import ShellActivities, ShellStepInput
from fact.worker.activities.workspace import WorkspaceActivities
from fact.worker.reporting import StepReporter
from fact.worker.runners import ExecExit, ExecOutput, LocalRunner
from httpx import AsyncClient
from temporalio.exceptions import ApplicationError
from temporalio.testing import ActivityEnvironment

FULL_NAME = "acme/widget"
PY = sys.executable
BIG = 6000
SUMMARY_MAX = 2048
TAIL_MAX = 4096


def _git(*args: str, cwd: Path) -> str:
    done = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=True)  # noqa: S603, S607
    return done.stdout.strip()


def _cmd(code: str) -> str:
    """One YAML list item: an argv running this Python snippet."""
    return f"  - [{PY!r}, '-c', {code!r}]\n"


def _repo_yaml(**sections: list[str]) -> str:
    return "".join(f"{name}:\n{''.join(_cmd(c) for c in cmds)}" for name, cmds in sections.items())


@pytest.fixture(scope="module")
def remote(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Read-only for the tests (each clones its own mirror), so one remote serves the whole module."""
    tmp_path = tmp_path_factory.mktemp("remote")
    bare, seed = tmp_path / "remote.git", tmp_path / "seed"
    _git("init", "--bare", "-b", "main", str(bare), cwd=tmp_path)
    _git("clone", str(bare), str(seed), cwd=tmp_path)
    _git("config", "user.name", "seed", cwd=seed)
    _git("config", "user.email", "seed@example.com", cwd=seed)
    (seed / ".fact").mkdir()
    failing = f"print('x' * {BIG}); print('FAILURE HERE'); raise SystemExit(3)"
    text = _repo_yaml(
        lint=["print('lint ok')"],
        test=["print('test one')", failing, "print('never runs')"],
    )
    (seed / ".fact" / "repo.yaml").write_text(text + "build:\n  - ['definitely-not-a-program-xyz']\n", encoding="utf-8")
    _git("add", ".", cwd=seed)
    _git("commit", "-m", "init", cwd=seed)
    _git("push", "origin", "HEAD:main", cwd=seed)
    return bare


@pytest.fixture
def reporter(client: AsyncClient, tmp_path: Path) -> StepReporter:
    return StepReporter("http://test", client, log_dir=tmp_path / "logs")


@pytest.fixture
def shell(settings: Settings, reporter: StepReporter) -> ShellActivities:
    return ShellActivities(LocalRunner(settings), reporter)


@pytest.fixture
async def handle(settings: Settings, remote: Path, reporter: StepReporter, run_id: str) -> WorkspaceHandle:
    runner = LocalRunner(settings, remote_url=lambda _n: remote.as_uri())
    repo = RepoCheckout(full_name=FULL_NAME, default_branch="main", branch="fact/t")
    spec = WorkspaceSpec(run_id=run_id, task_key="gh:acme/widget#107", repos=[repo])
    return await ActivityEnvironment().run(WorkspaceActivities(runner, reporter).prepare_workspace, spec)


def _input(run_id: str, handle: WorkspaceHandle, check: str, **extra: object) -> ShellStepInput:
    return ShellStepInput.model_validate(
        {
            "run_id": run_id,
            "stage_id": check,
            "attempt": 1,
            "handle": handle,
            "repo": FULL_NAME,
            "check": check,
            **extra,
        }
    )


def _write_repo_yaml(handle: WorkspaceHandle, **sections: list[str]) -> None:
    (Path(handle.repos[FULL_NAME]) / ".fact" / "repo.yaml").write_text(_repo_yaml(**sections), encoding="utf-8")


async def test_prepare_workspace_reports_step(client: AsyncClient, run_id: str, handle: WorkspaceHandle) -> None:
    assert (Path(handle.repos[FULL_NAME]) / ".fact" / "repo.yaml").exists()
    (step,) = (await client.get(f"/api/v1/runs/{run_id}")).json()["steps"]
    assert (step["stage_id"], step["executor"], step["outcome"]) == ("prepare", "shell", "passed")


async def test_passing_check(shell: ShellActivities, run_id: str, handle: WorkspaceHandle) -> None:
    result = await ActivityEnvironment().run(shell.shell_step, _input(run_id, handle, "lint"))
    assert result.outcome == "passed"
    assert result.log_ref is not None


@pytest.mark.parametrize(("repos", "name"), [(1, "lint"), (2, f"lint ({FULL_NAME})")])
async def test_check_step_is_named_after_its_check(  # noqa: PLR0913, PLR0917
    shell: ShellActivities, client: AsyncClient, run_id: str, handle: WorkspaceHandle, repos: int, name: str
) -> None:
    if repos > 1:  # a run with several repositories names the repository too
        handle = handle.model_copy(update={"repos": {**handle.repos, "acme/other": handle.root}})
    await ActivityEnvironment().run(shell.shell_step, _input(run_id, handle, "lint", stage_id="lint"))
    steps = (await client.get(f"/api/v1/runs/{run_id}")).json()["steps"]
    assert [s["name"] for s in steps if s["stage_id"] == "lint"] == [name]


@pytest.mark.parametrize(
    ("code", "outcome", "commits"),
    [
        ("open('fixed.txt', 'w').close()", "passed", True),
        ("open('fixed.txt', 'w').close(); raise SystemExit(1)", "failed_checks", True),  # what it could fix is kept
        ("print('clean')", "passed", False),
    ],
)
async def test_a_check_commits_its_fixes_whatever_its_outcome(  # noqa: PLR0913
    shell: ShellActivities, run_id: str, handle: WorkspaceHandle, code: str, outcome: str, *, commits: bool
) -> None:
    clone = Path(handle.repos[FULL_NAME])
    _write_repo_yaml(handle, lint=[code])
    _git("commit", "-am", "config", cwd=clone)
    result = await ActivityEnvironment().run(
        shell.shell_step, _input(run_id, handle, "lint", commit_message="style: lint fixes")
    )
    assert result.outcome == outcome
    assert ("fix_commit" in result.outputs) is commits
    assert _git("log", "-1", "--format=%s", cwd=clone) == ("style: lint fixes" if commits else "config")


async def test_failing_check_stops_and_keeps_output(
    shell: ShellActivities, client: AsyncClient, run_id: str, handle: WorkspaceHandle
) -> None:
    result = await ActivityEnvironment().run(shell.shell_step, _input(run_id, handle, "test"))
    assert result.outcome == "failed_checks"
    assert "FAILURE HERE" in result.summary
    assert "exited with 3" in result.summary
    assert len(result.summary.encode()) <= SUMMARY_MAX
    assert "FAILURE HERE" in result.outputs["failure_output"]
    assert len(result.outputs["failure_output"].encode()) <= TAIL_MAX
    assert result.log_ref is not None
    log = (await client.get(f"/api/v1/artifacts/{result.log_ref}")).text
    assert "test one" in log
    assert "FAILURE HERE" in log
    assert "never runs" not in log


async def test_missing_program_is_failed_check(
    shell: ShellActivities, client: AsyncClient, run_id: str, handle: WorkspaceHandle
) -> None:
    result = await ActivityEnvironment().run(shell.shell_step, _input(run_id, handle, "build"))
    assert result.outcome == "failed_checks"
    assert "exited with 127" in result.summary
    assert result.log_ref is not None
    log = (await client.get(f"/api/v1/artifacts/{result.log_ref}")).text
    assert "[Errno 2]" in log or "[WinError 2]" in log  # the OS error says what was missing


async def test_branch_repo_yaml_applies(shell: ShellActivities, run_id: str, handle: WorkspaceHandle) -> None:
    _write_repo_yaml(handle, test=["print(1)"])
    result = await ActivityEnvironment().run(shell.shell_step, _input(run_id, handle, "test"))
    assert result.outcome == "passed"


async def test_a_check_past_its_limit_is_stopped_with_its_output_so_far(
    shell: ShellActivities, client: AsyncClient, run_id: str, handle: WorkspaceHandle
) -> None:
    _write_repo_yaml(handle, test=["import time; print('halfway', flush=True); time.sleep(60)"])
    result = await ActivityEnvironment().run(shell.shell_step, _input(run_id, handle, "test", timeout_s=1.5))
    assert result.outcome == "stopped_by_monitor"
    assert "ran past its 0.025 min limit" in result.summary
    assert result.outputs["failure_output"] == "halfway"
    assert "ran past its 0.025 min limit" in failure_context(
        [(CheckResult(name="test", outcome=result.outcome), result)]
    )
    log = (await client.get(f"/api/v1/artifacts/{result.log_ref}")).text
    assert "halfway\ncommand ran past its 0.025 min limit" in log


async def test_unknown_repo_and_missing_config_are_non_retryable(
    shell: ShellActivities, run_id: str, handle: WorkspaceHandle
) -> None:
    other = _input(run_id, handle, "lint", repo="acme/other")
    with pytest.raises(ApplicationError) as err:
        await ActivityEnvironment().run(shell.shell_step, other)
    assert err.value.non_retryable
    (Path(handle.repos[FULL_NAME]) / ".fact" / "repo.yaml").unlink()
    with pytest.raises(ApplicationError) as err2:
        await ActivityEnvironment().run(shell.shell_step, _input(run_id, handle, "lint"))
    assert err2.value.non_retryable


class _RecordingRunner(LocalRunner):
    """Records each command instead of running it, and says it passed."""

    def __init__(self, settings: Settings) -> None:
        super().__init__(settings)
        self.argvs: list[list[str]] = []

    async def exec(  # type: ignore[override]
        self,
        handle: WorkspaceHandle,  # noqa: ARG002
        argv: Sequence[str],
        *_: object,
        **__: object,
    ) -> AsyncIterator[ExecOutput]:
        self.argvs.append(list(argv))
        yield ExecExit(0)


@pytest.mark.parametrize(
    ("role", "extra", "command"),
    [
        ("factory", "", ["uv", "run", "python", "-m", "fact.sdk.check", ".fact"]),  # the workspace's own SDK
        # a key this version does not know (a branch renaming one): still the workspace's own SDK
        ("factory", "renamed_key: x\n", ["uv", "run", "python", "-m", "fact.sdk.check", ".fact"]),
        ("app", "", check_command(factory=False)),  # fact `main` through uvx
    ],
)
async def test_fact_check_runs_fact_sdk_check_in_the_clone(  # noqa: PLR0913, PLR0917
    settings: Settings,
    reporter: StepReporter,
    run_id: str,
    handle: WorkspaceHandle,
    role: str,
    extra: str,
    command: list[str],
) -> None:
    project = f"name: acme\nfact: '~0.30'\nrepositories: [{{full_name: {FULL_NAME}, role: {role}}}]\n"
    project += extra
    (Path(handle.repos[FULL_NAME]) / ".fact" / "project.yaml").write_text(project, encoding="utf-8")
    runner = _RecordingRunner(settings)

    result = await ActivityEnvironment().run(
        ShellActivities(runner, reporter).shell_step, _input(run_id, handle, "fact_check")
    )

    assert result.outcome == "passed"
    assert runner.argvs == [command]


async def test_fact_dir_changed_sees_any_change_to_fact_since_the_base(
    shell: ShellActivities, handle: WorkspaceHandle
) -> None:
    clone = Path(handle.repos[FULL_NAME])

    async def changed() -> bool:
        spec = FactDirChangedInput(handle=handle, repo=FULL_NAME, default_branch="main")
        return await ActivityEnvironment().run(shell.fact_dir_changed, spec)

    (clone / "README.md").write_text("outside .fact/\n", encoding="utf-8")
    assert not await changed()
    repo_yaml = clone / ".fact" / "repo.yaml"
    repo_yaml.write_text(repo_yaml.read_text(encoding="utf-8") + "# edited\n", encoding="utf-8")
    assert await changed()  # a tracked file, not committed
    _git("checkout", "--", ".fact", cwd=clone)
    (clone / ".fact" / "workflows").mkdir()
    (clone / ".fact" / "workflows" / "new.py").write_text("", encoding="utf-8")
    assert await changed()  # a new file
    _git("add", ".fact", cwd=clone)
    _git("-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-qm", "wf", cwd=clone)
    assert await changed()  # committed on the branch


async def test_workspace_changed_sees_a_commit_off_the_base_or_a_dirty_tree(
    settings: Settings, reporter: StepReporter, handle: WorkspaceHandle
) -> None:
    clone = Path(handle.repos[FULL_NAME])
    push = PushActivities(LocalRunner(settings), None, reporter)
    repo = RepoCheckout(full_name=FULL_NAME, default_branch="main", branch="fact/t")

    async def changed() -> bool:
        spec = WorkspaceChangedInput(handle=handle, repos=[repo])
        return await ActivityEnvironment().run(push.workspace_changed, spec)

    assert not await changed()  # the fresh branch, at its base
    (clone / "notes.md").write_text("a design\n", encoding="utf-8")
    assert await changed()  # an untracked file
    _git("add", ".", cwd=clone)
    _git("-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-qm", "notes", cwd=clone)
    assert await changed()  # a commit ahead of `origin/main`, the PR's base, as a resumed branch's
