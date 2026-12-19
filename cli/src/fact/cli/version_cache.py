"""
The uv cache an installed runner's versions are installed with: fact's own, so what it keeps per commit stays bounded.

Installing a version from git (`fact.cli.version_venvs`) leaves in uv's cache a checkout of that commit
(`git-v*/checkouts/<repository>/<commit>`), the wheels built from it (`sdists-v*/git/<repository>/<commit>`) and
each wheel unpacked (`archive-v*/<random id>`, which the sdists entry links to: a symlink, a junction on Windows),
which uv never removes but with the whole cache. So the versions are installed with a cache of their own,
`<data_dir>/versions/.uv-cache`, and nothing of fact's goes to the user's uv cache, which is never touched. Each
cleanup (`fact.cli.leftovers`) removes the entries of the commits no installed version, and no install in progress,
is: a commit folder is named by the commit's first characters, and the unpacked wheels its built wheels link to go
first, so a pass stopped half way never leaves one nothing links to. The repository's git database and the packages from
PyPI stay, since their size does not grow with the versions.

An entry is renamed `.trash-<name>` before it is deleted, so uv never takes a half-deleted one for a commit; one that
cannot be deleted yet (a file still held on Windows) goes at the next cleanup.
"""

import re
from collections.abc import Callable, Collection
from pathlib import Path

from fact.cli.removal import Report, delete, trash_path
from fact.core.pins import TRASH_PREFIX

CACHE_SUBDIR = ".uv-cache"  # under `versions/`: never a SHA, so never taken for a version
_HEX = re.compile(r"^[0-9a-f]{7,40}$")
_ENTRIES = ("git-v*/checkouts/*/*", "sdists-v*/git/*/*")  # one per commit of a repository installed from git
_ARCHIVES = "archive-v*"  # the unpacked wheels, each linked from the sdists entry it was built for
_DONE = ".ok"  # uv's marker beside a complete checkout


def commit_entries(cache: Path) -> list[Path]:
    """Return every per-commit entry of the cache, and the trash an earlier pass left: each checkout's marker first."""
    found = [p for pattern in _ENTRIES for p in cache.glob(pattern)]
    return sorted(found, key=lambda p: (not p.name.endswith(_DONE), p))


def _commit(entry: Path) -> str | None:
    name = entry.name.removesuffix(_DONE)
    return name if _HEX.match(name) else None


def _kept(commit: str, keep: Collection[str]) -> bool:
    """Whether a commit folder (its first characters) is one of `keep` (whole SHAs, or a build id's 12 characters)."""
    return any(sha.startswith(commit) or commit.startswith(sha) for sha in keep)


def bound_cache(cache: Path, keep: Callable[[], Collection[str]], report: Report) -> None:
    """
    Remove each per-commit entry of a commit `keep` does not name (whole SHAs, or a staging folder's first ones).

    `keep` is read once the entries are listed, so an install that starts meanwhile is among them.
    """
    entries = commit_entries(cache)
    kept = keep()
    for entry in entries:
        label = f"uv cache entry {entry.relative_to(cache).as_posix()}"
        if entry.name.startswith(TRASH_PREFIX):
            _remove_archives(cache, entry, report)
            report.remove(label, "left by an earlier cleanup", lambda p=entry: delete(p))
        elif (commit := _commit(entry)) is not None and not _kept(commit, kept):
            _remove_archives(cache, entry, report)
            report.remove(label, f"no installed version is commit {commit}", lambda p=entry: _remove(p))


def _remove_archives(cache: Path, entry: Path, report: Report) -> None:
    """Remove the unpacked wheels a removed sdists entry links to, before the entry, so none is left unlinked."""
    if not entry.is_dir() or entry.parent.parent.name != "git" or not entry.parent.parent.parent.match("sdists-v*"):
        return
    root = cache.resolve()
    for archive in linked_archives(cache, entry):
        label = f"uv cache entry {archive.relative_to(root).as_posix()}"
        report.remove(label, f"unpacked from {entry.name}, which goes", lambda p=archive: delete(p))


def linked_archives(cache: Path, entry: Path) -> list[Path]:
    """Return the existing folders of `archive-v*` the links at the top of an sdists entry point to."""
    archives = {p.resolve() for p in cache.glob(_ARCHIVES)}
    found: list[Path] = []
    for link in entry.iterdir():
        if link.is_symlink() or link.is_junction():
            target = link.resolve()  # canonical, as the archives are: a junction reads back as `\\?\C:\...`
            if target.parent in archives and target.is_dir():
                found.append(target)
    return found


def _remove(entry: Path) -> str | None:
    if entry.is_file():  # a checkout's marker: removed before its folder, so uv never trusts a partial one
        return delete(entry)
    trash = trash_path(entry)
    try:
        entry.rename(trash)
    except OSError as exc:
        return f"cannot rename it (still in use?): {exc}"
    return delete(trash)
