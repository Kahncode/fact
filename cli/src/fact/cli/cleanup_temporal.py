"""
The Temporal `fact cleanup` asks about old versions: the running one, else one it starts itself on `temporal.db`.

Only Temporal knows which versions runs are pinned to, and `fact dev` runs the local one. While it is off, cleanup holds
the dev lock (so no `fact dev` opens the same database meanwhile), starts the server alone on a free port, waits until
it answers and stops it at the end. The server is recorded as `fact dev`'s is, so one a killed cleanup leaves is
stopped by the next `fact dev` or `fact shutdown`. `--dry-run` changes nothing: it takes no lock, and its server runs on
a copy of the database in a temporary folder.

When none can be started, a note says why, the settings are returned as they are, and every older version is kept.
"""

import contextlib
import shutil
import socket
import tempfile
import time
from collections.abc import Generator
from pathlib import Path

from fact.cli import processes, temporal_admin
from fact.cli.dev_commands import temporal_argv, temporal_endpoint
from fact.cli.dev_lock import LOCK_NAME, AlreadyRunningError, DevLock, record_pin
from fact.cli.dev_setup import TEMPORAL_MISSING, find_temporal
from fact.cli.processes import Child, ChildSpec, RunDir
from fact.cli.removal import Report
from fact.cli.supervisor import port_open
from fact.core import generations
from fact.core.process_records import live_records
from fact.core.settings import Settings

NAME = "temporal"  # its record's name, the same as `fact dev`'s
HOLDER = "fact cleanup"
LOOPBACK = ("localhost", "127.0.0.1", "::1")
START_TIMEOUT_S = 45.0
POLL_S = 0.2


class _NotStartedError(RuntimeError):
    """Cleanup cannot start a Temporal of its own; its message says why."""


def _free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def _executable(settings: Settings, runs: RunDir) -> str:
    """Return the `temporal` to start; `_NotStartedError` when this machine cannot or must not start one."""
    host, _ = temporal_endpoint(settings)
    if host not in LOOPBACK:
        msg = f"it runs elsewhere ({settings.temporal.address})"
        raise _NotStartedError(msg)
    if NAME in live_records(runs.path):
        msg = "its process runs but does not answer"
        raise _NotStartedError(msg)
    if (exe := find_temporal()) is None:
        raise _NotStartedError(TEMPORAL_MISSING)
    return exe


def _wait_until_it_answers(child: Child, settings: Settings) -> None:
    deadline = time.monotonic() + START_TIMEOUT_S
    while not temporal_admin.answers(settings):
        if child.exited():
            msg = "it exited at its start"
            raise _NotStartedError(msg)
        if time.monotonic() > deadline:
            msg = f"it did not answer within {START_TIMEOUT_S:g} s"
            raise _NotStartedError(msg)
        time.sleep(POLL_S)


@contextlib.contextmanager
def _server(settings: Settings, exe: str, db: Path, runs: RunDir) -> Generator[Settings]:
    """Run Temporal alone on `db` and yield the settings that reach it; its process has ended on return."""
    port = _free_port()
    spec = ChildSpec(NAME, [*temporal_argv(exe, db, port), "--headless"], port=port, graceful=False)
    child = processes.start(spec, runs)
    try:
        temporal = settings.temporal.model_copy(update={"address": f"127.0.0.1:{port}"})
        reached = settings.model_copy(update={"temporal": temporal})
        _wait_until_it_answers(child, reached)
        yield reached
    finally:
        processes.stop(child, runs)


@contextlib.contextmanager
def _on_the_database(settings: Settings, exe: str, runs: RunDir) -> Generator[Settings]:
    lock = DevLock(settings.data_dir / LOCK_NAME, HOLDER)
    try:
        lock.acquire()
    except AlreadyRunningError as exc:
        raise _NotStartedError(str(exc)) from exc
    try:
        record_pin(settings.data_dir, None)  # the last `fact dev`'s: nothing runs from that pin now
        with _server(settings, exe, settings.temporal_db_path, runs) as reached:
            yield reached
    finally:
        lock.release()


@contextlib.contextmanager
def _on_a_copy(settings: Settings, exe: str) -> Generator[Settings]:
    if DevLock(settings.data_dir / LOCK_NAME).held():
        msg = "`fact dev` is running or starting"
        raise _NotStartedError(msg)
    # a killed server's files may stay held a moment on Windows: never a failed cleanup
    with tempfile.TemporaryDirectory(prefix="fact-cleanup-", ignore_cleanup_errors=True) as folder:
        for path in settings.data_dir.glob(f"{settings.temporal_db_path.name}*"):  # with SQLite's `-wal`, `-shm`
            shutil.copy2(path, folder)
        copy = Path(folder)
        with _server(settings, exe, copy / settings.temporal_db_path.name, RunDir(copy / "run")) as reached:
            yield reached


def _needed(settings: Settings) -> bool:
    """Return whether there is an older generation to ask about, and a local database, with no Temporal running."""
    older = generations.all_generations(generations.generations_dir(settings.data_dir))[:-1]
    return bool(older) and settings.temporal_db_path.is_file() and not port_open(*temporal_endpoint(settings))


@contextlib.contextmanager
def temporal_to_ask(settings: Settings, runs: RunDir, report: Report) -> Generator[Settings]:
    """Yield the settings that reach a Temporal: `settings` while it runs (or none can be started), else cleanup's own."""
    if not _needed(settings):
        yield settings
        return
    with contextlib.ExitStack() as stack:
        reached = settings
        try:
            exe = _executable(settings, runs)
            server = _on_a_copy(settings, exe) if report.dry_run else _on_the_database(settings, exe, runs)
            reached = stack.enter_context(server)
        except (_NotStartedError, OSError) as exc:
            report.note(f"Temporal is not running and cleanup could not start it: {exc}. Old versions are kept.")
        yield reached
