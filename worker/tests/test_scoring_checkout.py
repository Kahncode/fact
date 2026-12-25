"""
`checkout_result` on LocalRunner: a scoring run's dry clone put at each scored run's result in turn.

A dry run's result is its bundle applied on its base; a live run's, its pushed head, which the scoring run's clone
fetched as it was made (`RepoCheckout.results`). A result the clone cannot reach is named missing, the clone back on
its own branch.
"""

import subprocess
from pathlib import Path

import httpx
import pytest
from fact.core.dry_run import StoreResultInput, result_key
from fact.core.scorers import CheckoutResultInput, TargetResult
from fact.core.settings import Settings
from fact.core.types import RepoCheckout, WorkspaceSpec
from fact.worker.activities.result import ResultActivities
from fact.worker.activities.scoring import CheckoutActivities
from fact.worker.activities.workspace import WorkspaceActivities
from fact.worker.reporting import StepReporter
from fact.worker.runners import LocalRunner
from temporalio.testing import ActivityEnvironment

FULL_NAME = "acme/widget"


def _git(*args: str, cwd: Path) -> str:
    result = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=True)  # noqa: S603, S607
    return result.stdout.strip()


def _commit(clone: Path, name: str) -> str:
    (clone / name).write_text(f"{name}\n", encoding="utf-8")
    _git("add", ".", cwd=clone)
    _git("-c", "user.name=p", "-c", "user.email=p@example.com", "commit", "-m", name, cwd=clone)
    return _git("rev-parse", "HEAD", cwd=clone)


@pytest.fixture
def remote(tmp_path: Path) -> tuple[Path, str, str]:
    """Make a remote whose `main` is at the base and whose `pushed` branch holds a live run's head past it."""
    bare, seed = tmp_path / "remote.git", tmp_path / "seed"
    _git("init", "--bare", "-b", "main", str(bare), cwd=tmp_path)
    _git("clone", str(bare), str(seed), cwd=tmp_path)
    base = _commit(seed, "README.md")
    _git("push", "origin", "HEAD:main", cwd=seed)
    pushed = _commit(seed, "live.md")
    _git("push", "origin", "HEAD:pushed", cwd=seed)
    return bare, base, pushed


class _Store:
    """The artifact store: what `store_result` uploads, `checkout_result` downloads."""

    def __init__(self) -> None:
        self.files: dict[str, bytes] = {}

    async def upload(self, key: str, path: Path, *, scrubbed: bool = False) -> bool:  # noqa: ARG002
        self.files[key] = path.read_bytes()  # noqa: ASYNC240 - a test's small file
        return True

    async def download(self, key: str) -> bytes | None:
        return self.files.get(key)


def _repo(branch: str, base: str, results: list[str] | None = None) -> RepoCheckout:
    return RepoCheckout(full_name=FULL_NAME, default_branch="main", branch=branch, base_sha=base, results=results)


async def _dry_result(runner: LocalRunner, store: _Store, base: str) -> str:
    """Run a dry run's work (two commits on the base) and store its bundle; return its last commit."""
    repo = _repo("fact/bench-1", base)
    handle = await runner.prepare(WorkspaceSpec(run_id="run-dry", task_key="fact:acme/bench-1", repos=[repo], dry=True))
    clone = Path(handle.repos[FULL_NAME])
    _commit(clone, "one.md")
    last = _commit(clone, "two.md")
    spec = StoreResultInput(run_id="run-dry", handle=handle, repos=[repo])
    await ActivityEnvironment().run(ResultActivities(runner, store, dict).store_result, spec)  # type: ignore[arg-type]
    await runner.teardown(handle)
    return last


async def test_the_scoring_clone_goes_to_each_results_commit_and_names_one_it_cannot_reach(
    settings: Settings, remote: tuple[Path, str, str]
) -> None:
    bare, base, pushed = remote
    runner, store = LocalRunner(settings, remote_url=lambda _name: bare.as_uri()), _Store()
    last = await _dry_result(runner, store, base)
    repo = _repo("fact/scorer-judge", base, [pushed, base])
    scoring = WorkspaceSpec(run_id="run-score", task_key="fact:acme/scorer-judge", repos=[repo], dry=True)
    handle = await runner.prepare(scoring)
    clone = Path(handle.repos[FULL_NAME])
    checkout = CheckoutActivities(runner, store).checkout_result  # type: ignore[arg-type]

    async def at(target: str, result: TargetResult) -> tuple[str | None, str | None, list[str]]:
        spec = CheckoutResultInput(run_id="run-score", handle=handle, target=target, results=[result])
        done = await ActivityEnvironment().run(checkout, spec)
        assert done.repos[FULL_NAME].path == str(clone)
        return done.repos[FULL_NAME].head, done.repos[FULL_NAME].base, done.missing

    bundle = result_key("run-dry", FULL_NAME)
    assert await at("run-dry", TargetResult(full_name=FULL_NAME, base=base, bundle=bundle)) == (last, base, [])
    assert _git("rev-parse", "HEAD", cwd=clone) == last
    assert await at("run-live", TargetResult(full_name=FULL_NAME, head=pushed)) == (pushed, base, [])
    assert _git("rev-parse", "HEAD", cwd=clone) == pushed
    assert await at("run-gone", TargetResult(full_name=FULL_NAME, head="f" * 40)) == (None, None, [FULL_NAME])
    assert _git("rev-parse", "HEAD", cwd=clone) == base  # back on its own branch
    await runner.teardown(handle)


async def test_a_scoring_clone_the_default_branch_moved_past_is_not_behind_it(
    settings: Settings, client: httpx.AsyncClient, tmp_path: Path, remote: tuple[Path, str, str]
) -> None:
    bare, base, pushed = remote
    _git("push", "origin", f"{pushed}:main", cwd=tmp_path / "seed")  # `main` is past the scored run's base
    runner = LocalRunner(settings, remote_url=lambda _name: bare.as_uri())
    reporter = StepReporter("http://test", client, log_dir=tmp_path / "logs")
    repo = _repo("fact/scorer-judge", base, [base])
    scoring = WorkspaceSpec(run_id="run-score", task_key="fact:acme/scorer-judge", repos=[repo], dry=True)

    handle = await ActivityEnvironment().run(WorkspaceActivities(runner, reporter).prepare_workspace, scoring)

    clone = Path(handle.repos[FULL_NAME])
    assert _git("rev-parse", "origin/main", cwd=clone) == pushed  # it holds the newer head, for a live result's base
    assert handle.behind_base == []  # so the run fetches from no remote, which a dry clone has not
    await runner.teardown(handle)
