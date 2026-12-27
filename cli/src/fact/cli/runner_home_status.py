"""Whether a runner runs on the runner home, and what its heartbeats say of each pool (`fact runner status`)."""

import json
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from fact.cli import machine_size, runner_docker
from fact.cli.dev_lock import LOCK_NAME, DevLock
from fact.cli.harness_setup import HARNESSES
from fact.cli.runner_home import Home
from fact.cli.runner_reserves import reserve_lines
from fact.cli.runner_service import ServiceState
from fact.core.capacity import GONE_AFTER
from fact.core.runner_home import HEARTBEATS_SUBDIR, pool_env_file

CONNECT_WAIT_S = 180.0  # how long `join` waits for its pool's first heartbeat: a first start installs a version
LEAVE_WAIT_S = 150.0  # how long `leave` waits for a running runner to drop the pool: its next read and heartbeat
LEAVE_POLL_S = 2.0
STOP_WAIT_S = 60.0  # how long `uninstall` waits for the stopped service's runner to let the home go


def wait_dropped(folder: Path, pool: str, *, timeout_s: float = LEAVE_WAIT_S) -> None:
    """
    Return once no runner process of `folder` advertises `pool` any more, or after `timeout_s`.

    Each process overwrites its own heartbeat record, so once it read the home again its next heartbeat drops the pool.
    """
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        beats = heartbeats(folder, datetime.now(UTC))
        if not any(p.get("pool") == pool for b in beats for p in b.get("pools", [])):
            return
        time.sleep(LEAVE_POLL_S)


def wait_connected(folder: Path, pool: str, *, timeout_s: float = CONNECT_WAIT_S) -> bool:
    """Return whether a runner of `folder` got a heartbeat of `pool` through to the API, within `timeout_s`."""
    deadline = time.monotonic() + timeout_s
    while True:
        beats = heartbeats(folder, datetime.now(UTC))
        if any(b.get("ok") and any(p.get("pool") == pool for p in b.get("pools", [])) for b in beats):
            return True
        if time.monotonic() >= deadline:
            return False
        time.sleep(LEAVE_POLL_S)


def pool_runs(folder: Path, pool: str) -> list[str]:
    """Return the runs a running runner of `folder` holds a slot of `pool` for, by its heartbeats."""
    if not runner_running(folder):
        return []
    beats = heartbeats(folder, datetime.now(UTC))
    return sorted({r for b in beats for p in b.get("pools", []) if p.get("pool") == pool for r in p.get("runs", [])})


def runner_running(folder: Path) -> bool:
    """Whether a runner (or `fact dev`) runs on this data folder now."""
    return DevLock(folder / LOCK_NAME).held()


def heartbeats(folder: Path, now: datetime) -> list[dict[str, Any]]:
    """Return the heartbeats the runner processes of `folder` wrote within `GONE_AFTER`, newest first."""
    found = []
    for path in sorted((folder / HEARTBEATS_SUBDIR).glob("*.json")):
        try:
            beat = json.loads(path.read_text(encoding="utf-8"))
            sent = datetime.fromisoformat(beat["sent_at"])
        except OSError, ValueError, KeyError, TypeError:
            continue
        if now - sent <= GONE_AFTER:
            found.append(beat)
    return sorted(found, key=lambda b: b["sent_at"], reverse=True)


def error_reports(data: dict[str, Any]) -> str:
    """Whether the runner reports fact's own bugs to the factory's Sentry: on unless `sentry.report_errors` is false."""
    if (data.get("sentry") or {}).get("report_errors", True) is False:
        return "off (sentry.report_errors: false)"
    return "on (fact's own bugs, to the factory's Sentry when it has one; `sentry.report_errors: false` turns them off)"


def status_lines(home: Home, now: datetime | None = None, *, service: ServiceState | None = None) -> list[str]:
    """Return what `fact runner status` prints: the home, the service, the runner, its usage reserves and error reports, each pool, Docker."""
    data = home.read()
    entries = home.entries(data)
    running = runner_running(home.data_dir)
    lines = [
        home.named,
        f"API: {home.api or (data.get('api') or {}).get('url') or 'none'}",
        *([f"Service: {service}"] if service is not None else []),
        f"Runner: {'running' if running else 'not running'}",
        f"Slots: {(data.get('runner') or {}).get('slots') or 1}, shared by its pools",
        *([] if home.dev else reserve_lines(home)),
        f"Error reports: {error_reports(data)}",
    ]
    if not entries:
        return [*lines, "No pool: `fact runner join --api <url> --pool <project>/<pool> --token <token>`"]
    beats = heartbeats(home.data_dir, now or datetime.now(UTC)) if running else []
    in_docker = any(entry.get("type", "docker") == "docker" for entry in entries)
    docker = machine_size.docker() if in_docker else None
    for entry in entries:
        pool = entry.get("pool", "?")
        # the newest heartbeat the API took, as the API holds it: the one generation advertising counts the machine
        seen = [p for b in beats if b.get("ok") for p in b.get("pools", []) if p.get("pool") == pool][:1]
        runs = sorted({r for p in seen for r in p.get("runs", [])})
        lines.append(
            f"{pool}: {'connected' if seen else 'not connected'}, {entry.get('type', 'docker')}, "
            f"{len(runs)} run(s){': ' + ', '.join(runs) if runs else ''}"
        )
        if entry.get("type", "docker") == "docker":
            lines.append(f"  Docker: {runner_docker.described(docker)}")
        if home.token(entry) is None:
            lines.append(f"  no token: {entry.get('token_env') or 'token_env'} is not in {home.dotenv}")
        lines += [line for p in seen for line in _sign_in_lines(p.get("harness_sign_ins", {}), home.configure)]
        if lacking := sorted({name for p in seen for name in p.get("script_secrets_missing", [])}):
            alone = "" if home.dev else f", or in {pool_env_file(home.folder, pool)} for this pool alone"
            where = f"set it in {home.dotenv}{alone}"
            lines.append(f"  Script secrets missing: {', '.join(lacking)} ({where})")
    return [*lines, *(runner_docker.status_notices(docker, any_docker=home.dev) if in_docker else [])]


def _sign_in_lines(sign_ins: dict[str, str], configure: str) -> list[str]:
    """Return how each harness signs in for a pool, one line each, with the command that fixes a missing one."""
    names = {h.id: h.name for h in HARNESSES}
    fix = f" (`{configure}` signs it in)"
    return [f"  {names.get(h, h)}: {how}{fix if how == 'missing' else ''}" for h, how in sign_ins.items()]


def wait_stopped(folder: Path, *, timeout_s: float = STOP_WAIT_S) -> bool:
    """Return once no runner runs on `folder` (True), or False after `timeout_s`: a stopped service takes a moment."""
    deadline = time.monotonic() + timeout_s
    while runner_running(folder):
        if time.monotonic() >= deadline:
            return False
        time.sleep(LEAVE_POLL_S)
    return True
