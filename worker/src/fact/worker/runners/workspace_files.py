"""
The run lock (on the worker's disk, for both runners), `WORKSPACE.md`, and the checks of a workspace's names.

The locks are OS file locks (`filelock`), so they hold across worker processes and are released when a process dies.
Their names start with a dot, which no run id or repository name can, so they never collide with a run.
"""

import re
import stat
from collections.abc import Callable, Mapping
from pathlib import Path

from fact.core.types import WorkspaceSpec
from fact.worker.runners.base import RunnerError
from filelock import AsyncFileLock

WORKSPACE_MD = "WORKSPACE.md"
_RUN_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")

# a light workspace's clone (`WorkspaceSpec.shallow`): the tip of every branch, its files fetched as they are read,
# so a resumed task branch is found and a repository of any size clones in seconds
SHALLOW_CLONE = ("--depth", "1", "--no-single-branch", "--filter=blob:none")


def folder(full_name: str) -> str:
    return full_name.partition("/")[2]


_SAFE_NAME = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9._-]*$")


def check_full_name(full_name: str) -> None:
    """Refuse anything but `owner/repo` with safe parts: the name becomes a folder of the workspace."""
    owner, _, repo = full_name.partition("/")
    if not all(_SAFE_NAME.match(part) for part in (owner, repo)):
        msg = f"repository must be 'owner/repo', got {full_name!r}"
        raise RunnerError(msg)


def check_repos(spec: WorkspaceSpec) -> None:
    """Refuse repositories sharing a folder name, unsafe names and branch names that git would read as options."""
    names = [folder(r.full_name) for r in spec.repos]
    if len(set(names)) != len(names):
        msg = "two repositories share a folder name; the workspace needs distinct repo names"
        raise RunnerError(msg)
    for repo in spec.repos:
        check_full_name(repo.full_name)
        for branch in (repo.branch, repo.default_branch):
            if branch.startswith("-") or not branch.strip():
                msg = f"invalid branch name {branch!r}"
                raise RunnerError(msg)


def is_run_id(name: str) -> bool:
    return _RUN_ID.match(name) is not None


def check_run_id(run_id: str) -> None:
    if not _RUN_ID.match(run_id):
        msg = f"invalid run id {run_id!r}"
        raise RunnerError(msg)


def run_lock(root: Path) -> AsyncFileLock:
    """
    Return the lock of the run folder `root`, beside it: one `prepare` or `teardown` of a run at a time, anywhere.

    An attempt Temporal gave up on may still hold it (its worker hard-killed while git children ran).
    """
    root.parent.mkdir(parents=True, exist_ok=True)
    return AsyncFileLock(root.with_name(f".{root.name}.lock"))


def cache_lock(path: Path) -> AsyncFileLock:
    """
    Return the lock of the repository cache `path` (a folder, or a `docker` volume named under a folder), beside it.

    One refresh or clone of a cache at a time, across worker processes: a refresh deletes the config both read.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    return AsyncFileLock(path.with_name(f".{path.name}.lock"))


def make_writable_and_retry(func: Callable[[str], object], path: str, _exc: BaseException) -> None:
    """Git marks object files read-only; on Windows `rmtree` needs them writable."""
    Path(path).chmod(stat.S_IWRITE)
    func(path)


def workspace_md(spec: WorkspaceSpec, branches: Mapping[str, str]) -> str:
    """Return the text of `WORKSPACE.md`: the task and each repository's folder, role and branch."""
    lines = [
        "# Workspace",
        "",
        f"Task: `{spec.task_key}`. Every repository below is checked out side by side on its own branch.",
        "Commit locally; never push.",
        "",
        "| Folder | Repository | Role | Branch |",
        "| --- | --- | --- | --- |",
    ]
    lines.extend(
        f"| `{folder(r.full_name)}` | {r.full_name} | {r.role or '-'} | `{branches[r.full_name]}` |" for r in spec.repos
    )
    return "\n".join(lines) + "\n"


def write_workspace_md(root: Path, spec: WorkspaceSpec, branches: Mapping[str, str]) -> None:
    """Write `WORKSPACE.md` and rename it into place: its presence marks a finished workspace."""
    partial = root / f".{WORKSPACE_MD}.partial"
    partial.write_text(workspace_md(spec, branches), encoding="utf-8", newline="\n")
    partial.replace(root / WORKSPACE_MD)
