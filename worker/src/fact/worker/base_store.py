"""
The bases store on the runner's disk (`<data_dir>/repos/bases/`): bare repositories, and trees extracted from them.

It holds what `fact.worker.bases` fetches for the projects, and fact's own repository (`stock.git`) for a worker that
runs without a checkout of fact (an installed runner): `factory_repo` fetches the factory's commit there once per SHA,
which `extends: stock` (`.fact/`) and the built-in workflows (`builtin/.fact/`, `fact.worker.shipped_folder`) are read from.
Each tree is extracted once, by its hash (`trees/<tree>/`), and nothing writes it again.
"""

import asyncio
import os
import shutil
from pathlib import Path

from fact.core.project_extends import STOCK
from fact.sdk.extends import ExtendsError, extract_tree
from fact.worker.host_git import run_git
from fact.worker.load_errors import WorkflowLoadError, git_error
from fact.worker.runners.workspace_files import make_writable_and_retry

BASES_SUBDIR = Path("repos") / "bases"  # under `data_dir`: the runner's repository cache
TREES_DIR = "trees"  # in the store: each tree extracted once, by its hash


async def factory_repo(store: Path, checkout: Path, repository: str, factory: str) -> Path:
    """Return a repository holding the commit `factory`: the factory `checkout`, else the store's, fetched into it."""
    if await has_commit(checkout, factory):
        return checkout
    repo = store / f"{STOCK}.git"
    if not await has_commit(repo, factory):  # an installed runner: fetched once per SHA
        await init_bare(repo)
        await git(["fetch", "--quiet", "--depth", "1", repository, factory], repo)
    return repo


async def extracted(store: Path, repo: Path, tree: str) -> Path:
    """Return the tree's folder, extracted once (to a folder of its own, then renamed: never half of one)."""
    dest = store / TREES_DIR / tree
    if dest.is_dir():
        return dest
    dest.parent.mkdir(parents=True, exist_ok=True)
    partial = dest.with_name(f".{tree}.{os.getpid()}")
    await asyncio.to_thread(fresh, partial)
    try:
        await asyncio.to_thread(extract_tree, repo, tree, partial)
    except ExtendsError as exc:
        raise WorkflowLoadError(str(exc)) from exc
    await asyncio.to_thread(land, partial, dest)
    return dest


async def git(args: list[str], cwd: Path) -> str:
    code, lines = await run_git(args, cwd)
    if code != 0:
        raise git_error(args, cwd, code, lines)
    return "\n".join(lines)


async def has_commit(repo: Path, sha: str) -> bool:
    if not repo.exists():  # noqa: ASYNC240 - one stat, instant
        return False
    code, _ = await run_git(["cat-file", "-e", f"{sha}^{{commit}}"], repo)
    return code == 0


async def init_bare(repo: Path) -> None:
    if not (repo / "HEAD").exists():
        repo.parent.mkdir(parents=True, exist_ok=True)
        await git(["init", "--quiet", "--bare", str(repo)], repo.parent)


def fresh(path: Path) -> None:
    if path.exists():
        shutil.rmtree(path, onexc=make_writable_and_retry)


def land(partial: Path, dest: Path) -> None:
    """Rename `partial` to `dest`; another process's copy landed first: take it."""
    try:
        partial.rename(dest)
    except OSError:
        if not dest.is_dir():
            raise
        shutil.rmtree(partial, onexc=make_writable_and_retry)
