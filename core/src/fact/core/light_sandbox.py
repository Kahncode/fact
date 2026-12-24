"""
A chat's sandbox (`planning-sessions.md`, Light sessions share a sandbox per pool, and nothing waits on disk): names the worker and `fact cleanup` share.

A chat (a planning or AI edit run, `WorkspaceSpec.chat`) is a session folder. On a `docker` pool it is
`/workspace/<run_id>` in the pool's shared light container, `fact-light-<project>.<pool>-<hash>` (the hash covers its
image, its repository cache volume, the factory SHA whose `fact-harness` it mounts and the workflow's `docker run`
arguments, so sessions that would need another container get one), labeled `fact.light=<pool key>`, with a volume of the
same name at `/workspace`; projects never share one, as a pool is its project's. On a `local` pool it is the run's
workspace folder, `<workspaces_dir>/<run_id>`. Either holds `SESSION_MARKER`, which says the folder goes at its run's end.

`END_SESSION` ends a session in its container and deletes its folder (`/bin/sh -c END_SESSION <folder>`): it removes the
live processes' relay records (`fact.core.live_sessions`, a relay ends on its record's removal), kills every process
whose working directory is in the folder (the relay, its `claude` and what they started there: never a process of
another session, whose folder is another), prints their pids, then deletes the folder.

On the runner's disk, `<workspaces_dir>/.light/<container>` holds when a session last used the container (`last_used`), and
the lock beside it (`lock_file`) makes its start, its idle stop and its removal by the runner's cleanup take turns.
"""

import hashlib
from collections.abc import Iterable
from pathlib import Path, PurePosixPath

from fact.core.pools import pool_slug
from fact.core.sandboxes import HASH_CHARS

LIGHT_PREFIX = "fact-light-"  # a pool's shared light container and its volume
LABEL_LIGHT = "fact.light"  # the pool key, on a shared light container and its volume
SESSIONS = PurePosixPath("/workspace")  # in a shared light container: one folder per session, `<run_id>`
USED_DIR = ".light"  # under `workspaces_dir`: when each shared container was last used, and its lock
SESSION_MARKER = ".fact-session"  # in a session folder: a chat's, deleted at its run's end
END_SESSION = (
    'rm -f "$0"/.fact-harness/live/relay-*.json; '
    "for p in /proc/[0-9]*; do "
    'c=$(readlink "$p/cwd" 2>/dev/null) || continue; '
    'case "$c" in "$0"|"$0"/*) kill -KILL "${p#/proc/}" 2>/dev/null && echo "${p#/proc/}";; esac; '
    'done; rm -rf "$0"'
)


def light_container(pool: str, parts: Iterable[str]) -> str:
    """Name the shared light container (and its volume) of `pool` (its key) for a session needing `parts`."""
    digest = hashlib.sha256("\0".join(parts).encode()).hexdigest()[:HASH_CHARS]
    return f"{LIGHT_PREFIX}{pool_slug(pool)}-{digest}"


def session_root(run_id: str) -> PurePosixPath:
    """Return a session's folder in its shared light container."""
    return SESSIONS / run_id


def used_file(workspaces_dir: Path, container: str) -> Path:
    """Return the file holding when a session last used the container (epoch seconds)."""
    return workspaces_dir / USED_DIR / container


def lock_file(workspaces_dir: Path, container: str) -> Path:
    """Return the container's lock file, its folder made."""
    used = used_file(workspaces_dir, container)
    used.parent.mkdir(parents=True, exist_ok=True)
    return used.with_name(f".{container}.lock")


def last_used(workspaces_dir: Path, container: str) -> float | None:
    """Return when a session last used the container; None when the runner has no record of it."""
    try:
        return float(used_file(workspaces_dir, container).read_text(encoding="utf-8"))
    except OSError, ValueError:
        return None
