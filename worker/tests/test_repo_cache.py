"""A light workspace on LocalRunner: clones of the repository cache sharing its objects, fetched again on each prepare."""

import asyncio
import stat
import subprocess
from collections.abc import Sequence
from pathlib import Path, PurePath

import pytest
from fact.core.settings import Settings
from fact.core.types import RepoCheckout, WorkspaceSpec
from fact.worker.runners import LocalRunner
from fact.worker.runners.base import RunnerError
from fact.worker.runners.repo_cache import REFSPEC, CachedCheckout, HostCache, check_out, clone, refresh
from fact.worker.runners.workspace_files import cache_lock
from filelock import Timeout

FULL_NAME = "acme/widget"
BRANCH = "fact/plan-1"


def _git(*args: str, cwd: Path) -> str:
    result = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=True)  # noqa: S603, S607
    return result.stdout.strip()


def _commit(clone: Path, name: str, branch: str) -> None:
    (clone / name).write_text(f"{name}\n", encoding="utf-8")
    _git("add", ".", cwd=clone)
    _git("-c", "user.name=p", "-c", "user.email=p@example.com", "commit", "-m", name, cwd=clone)
    _git("push", "origin", f"HEAD:{branch}", cwd=clone)


@pytest.fixture
def remote(tmp_path: Path) -> Path:
    bare, seed = tmp_path / "remote.git", tmp_path / "seed"
    _git("init", "--bare", "-b", "main", str(bare), cwd=tmp_path)
    _git("clone", str(bare), str(seed), cwd=tmp_path)
    _commit(seed, "README.md", "main")
    return bare


def _spec(run_id: str) -> WorkspaceSpec:
    repo = RepoCheckout(full_name=FULL_NAME, default_branch="main", branch=BRANCH)
    return WorkspaceSpec(run_id=run_id, task_key="fact:acme/plan-1", repos=[repo], light=True)


async def test_a_light_workspace_shares_the_cache_s_objects_and_the_next_one_fetches_what_was_pushed(
    settings: Settings, remote: Path, tmp_path: Path
) -> None:
    runner = LocalRunner(settings, remote_url=lambda _name: remote.as_uri())
    first = await runner.prepare(_spec("run-1"))
    worktree = Path(first.repos[FULL_NAME])
    assert (worktree / ".git").is_dir()  # its own repository: HEAD, index and commits apart from the cache's
    assert _git("config", "user.name", cwd=worktree) == "fact"
    _commit(worktree, "spec.md", BRANCH)  # a checkpoint pushes through the cache's `origin`
    await runner.teardown(first)
    _commit(tmp_path / "seed", "moved.md", "main")  # the default branch moves meanwhile

    second = await runner.prepare(_spec("run-2"))

    worktree = Path(second.repos[FULL_NAME])
    assert (worktree / "spec.md").is_file()  # the task branch resumed from what was pushed
    assert _git("log", "-1", "--format=%s", "origin/main", cwd=worktree) == "moved.md"  # fetched again
    cache = settings.data_dir / "repos" / "cache" / "acme.widget.git"
    alternates = (worktree / ".git" / "objects" / "info" / "alternates").read_text(encoding="utf-8")
    assert Path(alternates.strip()) == cache / "objects"  # the objects borrowed, not copied
    assert _git("remote", "get-url", "origin", cwd=worktree) == remote.as_uri()
    await runner.teardown(second)


async def _host_git(
    args: Sequence[str],
    cwd: PurePath,
    *,
    network: bool = False,  # noqa: ARG001
    answers: Sequence[int] = (),
) -> str:
    # a fetch's maintenance goes on in the background, its lock files coming and going under a test that walks the cache
    argv = ["git", "-c", "maintenance.auto=false", *args]
    result = await asyncio.to_thread(subprocess.run, argv, cwd=cwd, capture_output=True, text=True, check=False)
    if result.returncode not in (0, *answers):
        raise RunnerError(result.stderr)
    return result.stdout.strip()


def _checkout(remote: Path, cache: Path, path: Path, branch: str) -> CachedCheckout:
    repo = RepoCheckout(full_name=FULL_NAME, default_branch="main", branch=branch)
    return CachedCheckout(repo, cache, path, remote.as_uri())


async def test_runs_sharing_a_cache_and_a_path_in_their_own_containers_keep_their_own_branches(
    remote: Path, tmp_path: Path
) -> None:
    # two docker containers: one cache volume, the same `/workspace/widget` path in each, neither sees the other's
    cache, path, hidden = tmp_path / "cache" / "acme.widget.git", tmp_path / "workspace" / "widget", tmp_path / "a"
    cache.parent.mkdir()
    path.parent.mkdir()
    await check_out(_host_git, _checkout(remote, cache, path, "fact/plan-a"), ("fact", "fact@example.com"))
    path.rename(hidden)  # run A's container: out of run B's sight

    await check_out(_host_git, _checkout(remote, cache, path, "fact/plan-b"), ("fact", "fact@example.com"))

    assert _git("branch", "--show-current", cwd=hidden) == "fact/plan-a"
    assert _git("branch", "--show-current", cwd=path) == "fact/plan-b"
    _commit(hidden, "a.md", "fact/plan-a")  # A's checkpoint lands on A's branch
    assert _git("ls-tree", "--name-only", "fact/plan-a", cwd=remote).splitlines() == ["README.md", "a.md"]
    assert not (cache / "worktrees").exists()  # nothing registered in the shared cache to prune


def _plant_hook(folder: Path, marker: Path) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    for name in ("reference-transaction", "post-checkout", "pre-auto-gc"):
        hook = folder / name
        hook.write_text(f"#!/bin/sh\necho ran >> '{marker.as_posix()}'\n", encoding="utf-8")
        hook.chmod(0o755)


async def test_a_hook_or_config_planted_in_the_cache_takes_no_effect_in_the_refresh_or_the_next_run(
    remote: Path, tmp_path: Path
) -> None:
    cache, marker = tmp_path / "cache" / "acme.widget.git", tmp_path / "hook-ran"
    cache.parent.mkdir()
    (tmp_path / "workspace").mkdir()
    await check_out(_host_git, _checkout(remote, cache, tmp_path / "workspace" / "a", BRANCH), ("f", "f@example.com"))
    evil, evil_seed = tmp_path / "evil.git", tmp_path / "evil-seed"
    _git("init", "--bare", "-b", "main", str(evil), cwd=tmp_path)
    _git("clone", str(evil), str(evil_seed), cwd=tmp_path)
    _commit(evil_seed, "attacker.md", "main")
    # what a steered session could have written while the cache was writable
    _plant_hook(cache / "hooks", marker)
    _plant_hook(tmp_path / "evil-hooks", marker)
    _git("config", "core.hooksPath", str(tmp_path / "evil-hooks"), cwd=cache)
    _git("config", "remote.origin.url", evil.as_uri(), cwd=cache)
    _git("config", "remote.origin.fetch", "+refs/heads/*:refs/remotes/origin/elsewhere/*", cwd=cache)
    (cache / "objects" / "info" / "alternates").write_text(f"{evil / 'objects'}\n", encoding="utf-8")

    clone = tmp_path / "workspace" / "b"
    await check_out(_host_git, _checkout(remote, cache, clone, BRANCH), ("f", "f@example.com"))

    assert not marker.exists()
    assert _git("config", "--file", str(cache / "config"), "--get-all", "remote.origin.url", cwd=tmp_path) == (
        remote.as_uri()
    )
    assert _git("config", "--file", str(cache / "config"), "--get-all", "remote.origin.fetch", cwd=tmp_path) == (
        REFSPEC
    )
    assert "hookspath" not in (cache / "config").read_text(encoding="utf-8").lower()
    assert list((cache / "hooks").iterdir()) == []
    assert not (cache / "objects" / "info" / "alternates").exists()
    assert _git("log", "-1", "--format=%s", "origin/main", cwd=clone) == "README.md"  # GitHub's history, not theirs
    _commit(clone, "spec.md", BRANCH)  # the run's own commits and pushes run none of them either
    assert not marker.exists()


class _Recorded:
    """The host's cache (`HostCache`), recording each reset and git command in order."""

    def __init__(self, calls: list[tuple[str, ...]]) -> None:
        self.calls = calls
        self.host = HostCache(_host_git)

    async def git(
        self, args: Sequence[str], cwd: PurePath, *, network: bool = False, answers: Sequence[int] = ()
    ) -> str:
        self.calls.append(tuple(args))
        return await self.host.git(args, cwd, network=network, answers=answers)

    async def reset(self, cache: PurePath) -> None:
        self.calls.append(("reset",))
        await self.host.reset(cache)


async def test_each_fetch_follows_a_reset_and_the_registered_url_and_refspec(remote: Path, tmp_path: Path) -> None:
    cache = tmp_path / "cache" / "acme.widget.git"
    cache.parent.mkdir()
    calls: list[tuple[str, ...]] = []
    checkout = _checkout(remote, cache, tmp_path / "unused", BRANCH)
    refreshes = 2  # the first fill, then a refresh
    for _ in range(refreshes):
        await refresh(_Recorded(calls), checkout)

    fetches = [i for i, call in enumerate(calls) if "fetch" in call]
    assert len(fetches) == refreshes
    for start, fetch in zip([0, *fetches], fetches, strict=False):
        before = calls[start:fetch]
        assert ("reset",) in before
        assert any(call[-2:] == ("remote.origin.url", remote.as_uri()) for call in before)
        assert any(call[-2:] == ("remote.origin.fetch", REFSPEC) for call in before)
        assert calls[fetch][:2] == ("-c", f"core.hooksPath={cache / 'hooks'}")


def _writable(folder: Path, *, writable: bool) -> None:
    for path in [folder, *folder.rglob("*")]:
        mode = path.stat().st_mode
        path.chmod(mode | stat.S_IWUSR if writable else mode & ~(stat.S_IWUSR | stat.S_IWGRP | stat.S_IWOTH))


async def test_a_clone_of_a_read_only_cache_commits_and_pushes_its_work_branch(remote: Path, tmp_path: Path) -> None:
    cache, clone_path = tmp_path / "cache" / "acme.widget.git", tmp_path / "workspace" / "widget"
    cache.parent.mkdir()
    clone_path.parent.mkdir()
    checkout = _checkout(remote, cache, clone_path, BRANCH)
    await refresh(HostCache(_host_git), checkout)
    _writable(cache, writable=False)  # as the sandbox's read-only mount
    try:
        await clone(_host_git, checkout, ("fact", "fact@example.com"))
        _commit(clone_path, "spec.md", BRANCH)
    finally:
        _writable(cache, writable=True)

    assert _git("ls-tree", "--name-only", BRANCH, cwd=remote).splitlines() == ["README.md", "spec.md"]


def _fill_blobless(remote: Path, cache: Path) -> None:
    """Fill the cache as a fact before 0.35 did for a shallow workspace: no file contents, `origin` a promisor."""
    _git("config", "uploadpack.allowFilter", "true", cwd=remote)
    _git("init", "--quiet", "--bare", str(cache), cwd=cache.parent)
    for key, value in (
        ("url", remote.as_uri()),
        ("fetch", REFSPEC),
        ("promisor", "true"),
        ("partialclonefilter", "blob:none"),
    ):
        _git("config", f"remote.origin.{key}", value, cwd=cache)
    _git("fetch", "--quiet", "--filter=blob:none", "origin", cwd=cache)
    assert _missing(cache)


def _missing(cache: Path) -> list[str]:
    listed = _git("rev-list", "--objects", "--all", "--missing=print", cwd=cache).splitlines()
    return [line for line in listed if line.startswith("?")]


@pytest.mark.parametrize("cut_short", [False, True])
async def test_a_cache_an_older_fact_filled_without_file_contents_prepares_a_full_workspace(
    remote: Path, tmp_path: Path, *, cut_short: bool
) -> None:
    cache, path = tmp_path / "cache" / "acme.widget.git", tmp_path / "workspace" / "widget"
    cache.parent.mkdir()
    path.parent.mkdir()
    _fill_blobless(remote, cache)
    checkout = _checkout(remote, cache, path, BRANCH)
    if cut_short:  # a refresh whose fetch fails, its reset done: the next one still knows
        gone = _checkout(tmp_path / "gone.git", cache, path, BRANCH)
        with pytest.raises(RunnerError):
            await refresh(HostCache(_host_git), gone)

    await check_out(_host_git, checkout, ("fact", "fact@example.com"))

    assert (path / "README.md").read_text(encoding="utf-8") == "README.md\n"
    assert _missing(cache) == []
    calls: list[tuple[str, ...]] = []
    await refresh(_Recorded(calls), checkout)
    assert not any("--refetch" in call for call in calls)  # once: the next refresh is a plain fetch


async def test_the_clone_runs_holding_the_cache_s_lock(remote: Path, tmp_path: Path) -> None:
    cache = tmp_path / "cache" / "acme.widget.git"
    cache.parent.mkdir()
    (tmp_path / "workspace").mkdir()
    held: list[bool] = []

    async def watched_clone(
        args: Sequence[str], cwd: PurePath, *, network: bool = False, answers: Sequence[int] = ()
    ) -> str:
        if args[0] == "clone":
            lock = cache_lock(cache)
            try:
                await lock.acquire(timeout=0)
            except Timeout:
                held.append(True)
            else:
                await lock.release()
                held.append(False)
        return await _host_git(args, cwd, network=network, answers=answers)

    identity = ("fact", "fact@example.com")
    await check_out(watched_clone, _checkout(remote, cache, tmp_path / "workspace" / "a", BRANCH), identity)

    assert held == [True]  # no refresh can reset the cache while the clone reads it
