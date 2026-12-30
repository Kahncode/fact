"""Whether a runner runs on the runner home, and what its heartbeats say of each pool (`fact runner status`)."""

import json
import time
from collections import Counter
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from fact.cli import machine_size, runner_docker
from fact.cli.dev_lock import LOCK_NAME, DevLock
from fact.cli.harness_setup import HARNESSES
from fact.cli.runner_reserves import reserve_lines
from fact.cli.runner_service import ServiceState
from fact.core.capacity import GONE_AFTER
from fact.core.runner_home import HEARTBEATS_SUBDIR, pool_env_file
from fact.core.runner_home_files import Home

CONNECT_WAIT_S = 180.0  # how long `join` waits for its pool's first heartbeat: a first start installs a version
POLL_S = 2.0
SHORT_ID = 8  # how much of a run id a line shows
STOP_WAIT_S = 60.0  # how long `uninstall` waits for the stopped service's runner to let the home go


def wait_connected(folder: Path, pool: str, *, timeout_s: float = CONNECT_WAIT_S) -> bool:
    """Return whether a runner of `folder` got a heartbeat of `pool` through to the API, within `timeout_s`."""
    deadline = time.monotonic() + timeout_s
    while True:
        beats = heartbeats(folder, datetime.now(UTC))
        if any(b.get("ok") and any(p.get("pool") == pool for p in b.get("pools", [])) for b in beats):
            return True
        if time.monotonic() >= deadline:
            return False
        time.sleep(POLL_S)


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
    return "on"


def status_lines(home: Home, now: datetime | None = None, *, service: ServiceState | None = None) -> list[str]:
    """Return what `fact runner status` prints: what the machine's pools share, once, then each pool with what is its own."""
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
    if in_docker:
        lines.append(f"Docker: {runner_docker.described(docker)}")
    held = {entry.get("pool", "?"): _held(beats, entry.get("pool", "?")) for entry in entries}
    shared = _shared_sign_ins([beat.said.get("harness_sign_ins", {}) for beat in held.values() if beat.ok])
    lines += _sign_in_lines(shared, home.configure)
    for entry in entries:
        lines += _pool_lines(home, entry, held[entry.get("pool", "?")], shared)
    return [*lines, *(runner_docker.status_notices(docker, any_docker=home.dev) if in_docker else [])]


@dataclass(frozen=True)
class PoolBeat:
    """What the heartbeats on disk say of one pool."""

    ok: bool = False  # the API took the heartbeat
    refused: str | None = None  # why the API refused it
    said: dict[str, Any] = field(default_factory=dict)  # what the heartbeat said of the pool; {} with none
    answer: dict[str, Any] = field(default_factory=dict)  # what the API last answered of it, its pause and its runs
    answered_at: datetime | None = None

    @property
    def unanswered(self) -> bool:
        return bool(self.said) and not self.ok and not self.refused


def _held(beats: list[dict[str, Any]], pool: str) -> PoolBeat:
    """
    Return what the newest heartbeat the API took says of `pool`, or why the API refused the newest one, if it did.

    The newest it took is the one the API holds: the one generation advertising counts the machine. With none taken,
    the newest one, which holds the API's last answer.
    """
    listing = [(b, p) for b in beats for p in b.get("pools", []) if p.get("pool") == pool]
    if not listing:
        return PoolBeat()
    if refused := listing[0][0].get("refused"):
        return PoolBeat(refused=refused)
    beat, said = next(((b, p) for b, p in listing if b.get("ok")), listing[0])
    last = beat.get("answer") or {}
    answer = next((p for p in last.get("pools", []) if p.get("pool") == pool), {})
    at = datetime.fromisoformat(last["at"]) if answer else None
    return PoolBeat(ok=bool(beat.get("ok")), said=said, answer=answer, answered_at=at)


def _clock(moment: datetime) -> str:
    """Return a time as the machine's clock reads it, as the UI shows it in the browser's."""
    return f"{moment.astimezone():%Y-%m-%d %H:%M}"


def _pause(answer: dict[str, Any]) -> str:
    """Return until when the pool is paused, to follow how it runs on its line; "" when it is not."""
    if (pause := answer.get("pause")) is None:
        return ""
    until = pause.get("until")
    return f", paused until {_clock(datetime.fromisoformat(until)) if until else 'a person resumes it'}"


def _run_lines(beat: PoolBeat) -> list[str]:
    """
    Return the pool's runs, one line each: its task, its short id and its state, as the API answered them.

    A run on this machine the answer does not have (an API or a runner that says none, a run claimed since) has its id
    alone, so none that holds the machine goes unseen.
    """
    runs = beat.answer.get("runs", [])
    width = max((len(run["task"]) for run in runs), default=0)
    lines = [
        f"  {run['task']:<{width}}  {run['id'][:SHORT_ID]}  {run['status']}{f': {stage}' if (stage := run.get('stage')) else ''}"
        for run in runs
    ]
    known = {run["id"] for run in runs}
    unknown = sorted(set(beat.said.get("runs", [])) - known)
    return [*lines, *(f"  {run_id[:SHORT_ID]}  on this machine, state unknown" for run_id in unknown)]


def _pool_lines(home: Home, entry: dict[str, Any], beat: PoolBeat, shared: dict[str, str]) -> list[str]:
    """Return a pool's line, its runs, then only what is its own: a missing token or secret, a sign-in unlike `shared`."""
    pool = entry.get("pool", "?")
    said = beat.said if beat.ok else {}
    why = f" (the API refuses this runner's calls: {beat.refused})" if beat.refused else ""
    if beat.unanswered:
        why = " (the API does not answer)"
    connected = "connected" if beat.ok else f"not connected{why}"
    lines = [f"{pool}: {connected}, {entry.get('type', 'docker')}{_pause(beat.answer)}"]
    if beat.unanswered and beat.answered_at is not None:
        lines.append(f"  Last answer of the API, at {_clock(beat.answered_at)}:")
    lines += _run_lines(beat)
    if home.token(entry) is None:
        lines.append(f"  no token: {entry.get('token_env') or 'token_env'} is not in {home.dotenv}")
    own = {h: how for h, how in said.get("harness_sign_ins", {}).items() if how != shared.get(h)}
    lines += [f"  {line}" for line in _sign_in_lines(own, home.configure)]
    if lacking := sorted(set(said.get("script_secrets_missing", []))):
        alone = "" if home.dev else f", or in {pool_env_file(home.folder, pool)} for this pool alone"
        lines.append(f"  Script secrets missing: {', '.join(lacking)} (set it in {home.dotenv}{alone})")
    return lines


def _shared_sign_ins(sign_ins: list[dict[str, str]]) -> dict[str, str]:
    """Return how each harness signs in for most pools: a pool with a sign-in of its own may differ."""
    harnesses = dict.fromkeys(h for held in sign_ins for h in held)
    return {h: Counter(held[h] for held in sign_ins if h in held).most_common(1)[0][0] for h in harnesses}


def _sign_in_lines(sign_ins: dict[str, str], configure: str) -> list[str]:
    """Return how each harness signs in, one line each, with the command that fixes a missing one."""
    names = {h.id: h.name for h in HARNESSES}
    fix = f" (`{configure}` signs it in)"
    return [f"{names.get(h, h)}: {how}{fix if how == 'missing' else ''}" for h, how in sign_ins.items()]


def wait_stopped(folder: Path, *, timeout_s: float = STOP_WAIT_S) -> bool:
    """Return once no runner runs on `folder` (True), or False after `timeout_s`: a stopped service takes a moment."""
    deadline = time.monotonic() + timeout_s
    while runner_running(folder):
        if time.monotonic() >= deadline:
            return False
        time.sleep(POLL_S)
    return True
