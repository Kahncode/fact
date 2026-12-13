"""A dry run's workspace on LocalRunner: cut at its base SHA, no remote, and its result kept as a git bundle."""

import subprocess
from pathlib import Path

import pytest
from fact.core.dry_run import StoreResultInput, result_key
from fact.core.settings import Settings
from fact.core.types import RepoCheckout, WorkspaceHandle, WorkspaceSpec
from fact.worker.activities.result import ResultActivities
from fact.worker.runners import LocalRunner
from temporalio.testing import ActivityEnvironment

FULL_NAME = "acme/widget"
BRANCH = "fact/bench-1"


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
    """Make a remote whose `main` moved past the base; return the bare repository, the base SHA and the later one."""
    bare, seed = tmp_path / "remote.git", tmp_path / "seed"
    _git("init", "--bare", "-b", "main", str(bare), cwd=tmp_path)
    _git("clone", str(bare), str(seed), cwd=tmp_path)
    base = _commit(seed, "README.md")
    later = _commit(seed, "later.md")
    _git("push", "origin", "HEAD:main", cwd=seed)
    _git("push", "origin", "HEAD:other", cwd=seed)
    return bare, base, later


def _spec(run_id: str, base: str) -> WorkspaceSpec:
    repo = RepoCheckout(full_name=FULL_NAME, default_branch="main", branch=BRANCH, base_sha=base)
    return WorkspaceSpec(run_id=run_id, task_key="fact:acme/bench-1", repos=[repo], dry=True)


HELD_TOKEN = "sk-ant-oat01-" + "Zq7" * 20  # made up: the harness credential the runner holds
HELD = {"Claude Code OAuth token": HELD_TOKEN}


def _results(runner: LocalRunner, store: _Store) -> ResultActivities:
    return ResultActivities(runner, store, lambda: HELD)  # type: ignore[arg-type]


async def _prepare(settings: Settings, remote: Path, base: str) -> tuple[LocalRunner, WorkspaceHandle]:
    runner = LocalRunner(settings, remote_url=lambda _name: remote.as_uri())
    return runner, await runner.prepare(_spec("run-dry", base))


async def test_a_dry_clone_has_no_ref_past_its_base_and_no_remote(
    settings: Settings, remote: tuple[Path, str, str]
) -> None:
    bare, base, later = remote
    runner, handle = await _prepare(settings, bare, base)
    clone = Path(handle.repos[FULL_NAME])

    assert handle.dry
    assert _git("remote", cwd=clone) == ""
    refs = _git("for-each-ref", "--format=%(objectname) %(refname)", cwd=clone).splitlines()
    assert refs == [f"{base} refs/heads/{BRANCH}", f"{base} refs/remotes/origin/main"]  # the base, nothing after it
    assert _git("rev-parse", "HEAD", cwd=clone) == base
    with pytest.raises(subprocess.CalledProcessError):
        _git("cat-file", "-e", later, cwd=clone)  # the later commit is not even in its objects
    assert not (clone / ".git" / "objects" / "info" / "alternates").exists()  # nothing borrowed from the cache
    await runner.teardown(handle)


class _Store:
    """The reporter's upload, keeping what each key got."""

    def __init__(self) -> None:
        self.files: dict[str, bytes] = {}

    async def upload(self, key: str, path: Path, *, scrubbed: bool = False) -> bool:
        assert scrubbed  # a bundle is binary: stored as it is
        self.files[key] = path.read_bytes()  # noqa: ASYNC240 - a test's small file
        return True


async def test_the_result_bundle_applied_on_the_base_reproduces_the_last_commit(
    settings: Settings, remote: tuple[Path, str, str], tmp_path: Path
) -> None:
    bare, base, _ = remote
    runner, handle = await _prepare(settings, bare, base)
    clone = Path(handle.repos[FULL_NAME])
    _commit(clone, "one.md")
    last = _commit(clone, "two.md")
    store = _Store()
    spec = StoreResultInput(run_id="run-dry", handle=handle, repos=_spec("run-dry", base).repos)

    stored = await ActivityEnvironment().run(_results(runner, store).store_result, spec)

    key = result_key("run-dry", FULL_NAME)
    assert stored.bundles == {FULL_NAME: key}
    assert key == "runs/run-dry/result/acme.widget.bundle"
    bundle = tmp_path / "result.bundle"
    bundle.write_bytes(store.files[key])
    scorer = tmp_path / "scorer"
    _git("clone", "--quiet", str(bare), str(scorer), cwd=tmp_path)
    _git("checkout", "--quiet", base, cwd=scorer)
    _git("fetch", "--quiet", str(bundle), f"refs/heads/{BRANCH}", cwd=scorer)
    assert _git("rev-parse", "FETCH_HEAD", cwd=scorer) == last
    await runner.teardown(handle)


async def test_a_repository_with_no_commit_since_its_base_stores_no_bundle(
    settings: Settings, remote: tuple[Path, str, str]
) -> None:
    bare, base, _ = remote
    runner, handle = await _prepare(settings, bare, base)
    store = _Store()
    spec = StoreResultInput(run_id="run-dry", handle=handle, repos=_spec("run-dry", base).repos)

    stored = await ActivityEnvironment().run(_results(runner, store).store_result, spec)

    assert stored.bundles == {}
    assert store.files == {}
    await runner.teardown(handle)


async def test_a_result_holding_a_secret_the_runner_holds_is_never_stored(
    settings: Settings, remote: tuple[Path, str, str]
) -> None:
    bare, base, _ = remote
    runner, handle = await _prepare(settings, bare, base)
    clone = Path(handle.repos[FULL_NAME])
    (clone / "key.txt").write_text(f"{HELD_TOKEN}\n", encoding="utf-8")
    _commit(clone, "after.md")  # commits key.txt with it
    store = _Store()
    spec = StoreResultInput(run_id="run-dry", handle=handle, repos=_spec("run-dry", base).repos)

    stored = await ActivityEnvironment().run(_results(runner, store).store_result, spec)

    assert stored.bundles == {}
    assert store.files == {}  # nothing uploaded
    (found,) = stored.refused.values()
    assert list(stored.refused) == [FULL_NAME]
    assert "key.txt" in found
    assert "Claude Code OAuth token" in found
    assert HELD_TOKEN not in found  # named, never repeated
    await runner.teardown(handle)
