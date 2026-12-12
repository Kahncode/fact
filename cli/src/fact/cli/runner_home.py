"""
`fact runner join`, `leave`, `status`, `start`, `stop`, `service` and `uninstall`: this machine's runner and its home.

The runner home (`fact.core.runner_home`: the platform's user data folder, `FACT_DATA_DIR` overriding it) holds
`fact.yaml` (`api.url` and `runner.pools`, each entry its pool, slots, the variable holding its token and how the
runner runs it, never a token), `.env` (the tokens, `FACT_POOL_TOKEN_<n>`, and the secrets every pool shares) and
`pools/<project>.<pool>.env` (a pool's own, winning over `.env` for it alone). `join` adds a pool, after the API took
its token, `leave` revokes the token (`DELETE /api/v1/runner/token`) and removes it: a runner running reads the home
again every minute (`fact.worker.runner_role.read_again`), so neither needs a restart. With no runner running, `join`
installs the runner's user service when missing and starts it (`fact.cli.runner_service`; `--no-service`: the runner
in the foreground, `start_runner`). `status` shows the service and reads the last heartbeat each runner process wrote
(`<data_dir>/run/heartbeats/`, `fact.worker.capacity`). `start`, `stop` and `service install|uninstall` work the
service; `uninstall` removes it, revokes every pool token of the home and deletes the home after asking. Each command
operates this machine alone (`docs/spec/16-decisions.md`, The UI is the product). Never prints a token.
"""

import json
import os
import re
import shutil
import time
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Any

import httpx
import typer
import yaml
from dotenv import dotenv_values
from fact.cli.api_client import HTTP_TIMEOUT_S
from fact.cli.dev_lock import LOCK_NAME, DevLock
from fact.cli.runner_service import SERVICE_LOG, Service, ServiceError, ServiceState, service_for
from fact.core.capacity import GONE_AFTER
from fact.core.factory_project import is_factory
from fact.core.pools import pool_owner
from fact.core.runner_auth import MACHINE_HEADER, default_machine_id
from fact.core.runner_home import DATA_DIR_VAR, HEARTBEATS_SUBDIR, pool_env_file, runner_home
from fact.core.runner_settings import DOCKER_ONLY_FIELDS, RunnerPool, RunnerSettings, RunType
from fact.core.settings import CONFIG_VAR, reset_settings
from pydantic import ValidationError

CONFIG = "fact.yaml"
DOTENV = ".env"
TOKEN_VAR = "FACT_POOL_TOKEN_{}"  # noqa: S105 - the name of a variable, not a token
API_PREFIX = "/api/v1"
TRANSPORT: httpx.BaseTransport | None = None  # tests put a stand-in API here
LEAVE_WAIT_S = 150.0  # how long `leave` waits for a running runner to drop the pool: its next read and heartbeat
LEAVE_POLL_S = 2.0
STOP_WAIT_S = 60.0  # how long `uninstall` waits for the stopped service's runner to let the home go
SERVICE: Callable[[Path], Service] = service_for  # tests put a stand-in here


class HomeError(RuntimeError):
    """What the runner home cannot do, said to the person."""


class Home:
    """A runner home's files: `fact.yaml`, `.env` and the pools' env files."""

    def __init__(self, folder: Path) -> None:
        self.folder = folder
        self.config, self.dotenv = folder / CONFIG, folder / DOTENV

    def read(self) -> dict[str, Any]:
        """Return `fact.yaml` as written (`{}` when there is none)."""
        if not self.config.is_file():
            return {}
        data = yaml.safe_load(self.config.read_text(encoding="utf-8")) or {}
        if not isinstance(data, dict):
            msg = f"{self.config} is not a mapping"
            raise HomeError(msg)
        return data

    def write(self, data: dict[str, Any]) -> None:
        """Write `fact.yaml` whole, once its `runner` section validates."""
        RunnerSettings.model_validate(data.get("runner", {}))
        self.folder.mkdir(parents=True, exist_ok=True)
        _replace(self.config, yaml.safe_dump(data, sort_keys=False))

    def entries(self, data: dict[str, Any]) -> list[dict[str, Any]]:
        """Return `runner.pools` of `data`, made a list in it."""
        runner = data.setdefault("runner", {})
        if not isinstance(runner, dict):
            msg = f"{self.config}: `runner` is not a mapping"
            raise HomeError(msg)
        return runner.setdefault("pools", [])

    def env(self) -> dict[str, str]:
        """Return what `.env` sets."""
        if not self.dotenv.is_file():
            return {}
        return {k: v for k, v in dotenv_values(self.dotenv).items() if v is not None}

    def set_env(self, name: str, value: str | None) -> None:
        """Set `name` in `.env` (None: remove it), keeping every other line as written."""
        lines = self.dotenv.read_text(encoding="utf-8").splitlines() if self.dotenv.is_file() else []
        pattern = re.compile(rf"^\s*(export\s+)?{re.escape(name)}\s*=")
        kept = [line for line in lines if not pattern.match(line)]
        if value is not None:
            kept.append(f"{name}={value}")
        self.folder.mkdir(parents=True, exist_ok=True)
        _replace(self.dotenv, "".join(f"{line}\n" for line in kept))
        if os.name != "nt":
            self.dotenv.chmod(0o600)  # it holds the tokens

    def token(self, entry: dict[str, Any]) -> str | None:
        """Return the token of `entry` (the variable its `token_env` names: `.env`, else the environment)."""
        name = entry.get("token_env")
        if not name:
            return None
        return self.env().get(name) or os.environ.get(name) or None

    def free_token_var(self, data: dict[str, Any]) -> str:
        """Return the first `FACT_POOL_TOKEN_<n>` that neither an entry nor `.env` uses."""
        used = {e.get("token_env") for e in self.entries(data)} | set(self.env())
        n = 1
        while TOKEN_VAR.format(n) in used:
            n += 1
        return TOKEN_VAR.format(n)


def _replace(path: Path, text: str) -> None:
    """Write `path` through a temporary file, so a runner reading it never sees half of it."""
    temporary = path.with_name(f".{path.name}.tmp")
    temporary.write_text(text, encoding="utf-8")
    temporary.replace(path)


def _find(entries: list[dict[str, Any]], pool: str) -> dict[str, Any] | None:
    return next((e for e in entries if e.get("pool") == pool), None)


def _client(api: str, token: str) -> httpx.Client:
    headers = {"Authorization": f"Bearer {token}", MACHINE_HEADER: default_machine_id()}
    return httpx.Client(base_url=api.rstrip("/"), headers=headers, timeout=HTTP_TIMEOUT_S, transport=TRANSPORT)


def check_token(api: str, pool: str, token: str) -> None:
    """
    Raise `HomeError` unless the API takes `token` as a pool token of `pool`'s project (`GET /api/v1/runner/projects`).

    The API gives a runner nothing of its pools (`docs/spec/19-cloud.md`, A runner decides how it runs a pool): the
    projects its token reaches say the token is a pool token, of that project's. The factory project is listed for
    every pool token, so a token of a factory pool is one that reaches no other project. Which pool of its project
    the token is of, the API does not say: a token of another pool of the same project passes here, and the runner's
    calls are refused once it serves it.
    """
    try:
        with _client(api, token) as http:
            response = http.get(f"{API_PREFIX}/runner/projects")
    except httpx.HTTPError as exc:
        msg = f"the API at {api} did not answer: {exc}"
        raise HomeError(msg) from exc
    if response.status_code in {401, 403}:
        msg = f"the API refuses this token ({response.status_code}): make a new one for {pool}"
        raise HomeError(msg)
    if response.is_error:
        msg = f"the API answered {response.status_code} for the token's projects"
        raise HomeError(msg)
    owner = pool_owner(pool)
    projects = {name for p in response.json() if not is_factory(name := str(p.get("name")))}
    if projects if is_factory(owner) else owner not in projects:
        msg = f"this token is not a token of {pool}: make one in that project's Settings, Runners"
        raise HomeError(msg)


def revoke(api: str, token: str) -> bool:
    """Revoke `token` (`DELETE /api/v1/runner/token`); return False when it was revoked already."""
    try:
        with _client(api, token) as http:
            response = http.delete(f"{API_PREFIX}/runner/token")
    except httpx.HTTPError as exc:
        msg = f"the API at {api} did not answer, the token is not revoked: {exc}"
        raise HomeError(msg) from exc
    if response.status_code in {401, 404}:  # unknown or revoked already
        return False
    if response.is_error:
        msg = f"the API answered {response.status_code}: the token is not revoked"
        raise HomeError(msg)
    return True


def add_pool(  # noqa: PLR0913 - what `join` takes
    home: Home,
    *,
    api: str,
    pool: str,
    token: str,
    run_type: RunType | None = None,
    slots: int | None = None,
    env_file: Path | None = None,
) -> None:
    """Add `pool` to the home, or replace its entry and token: its token in `.env`, its entry in `fact.yaml`."""
    try:
        RunnerPool(pool=pool, type=run_type or "docker", slots=slots)
    except ValidationError as exc:
        msg = f"--pool names a pool as <project>/<pool>, not {pool!r}"
        raise HomeError(msg) from exc
    if env_file is not None and not env_file.is_file():
        msg = f"--env-file {env_file} is not a file"
        raise HomeError(msg)
    data = home.read()
    entries = home.entries(data)
    current = (data.get("api") or {}).get("url")
    if current and current.rstrip("/") != api.rstrip("/") and any(e.get("pool") != pool for e in entries):
        msg = f"this runner serves the API at {current}: one runner home joins one factory"
        raise HomeError(msg)
    check_token(api, pool, token)
    old = _find(entries, pool)
    entry: dict[str, Any] = {"pool": pool}
    if slots is not None:
        entry["slots"] = slots
    entry["token_env"] = (old or {}).get("token_env") or home.free_token_var(data)
    if run_type is not None:
        entry["type"] = run_type
    if old is not None and (run_type or "docker") == "docker":  # the limits written by hand stay
        entry |= {k: v for k, v in old.items() if k in DOCKER_ONLY_FIELDS}
    entries[:] = [e for e in entries if e.get("pool") != pool] + [entry]
    data.setdefault("api", {})["url"] = api.rstrip("/")
    home.set_env(entry["token_env"], token)  # before the entry: a runner reading the entry finds its token
    if env_file is not None:
        target = pool_env_file(home.folder, pool)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(env_file, target)
    home.write(data)


def remove_pool(home: Home, pool: str, *, wait: Callable[[], None] = lambda: None) -> bool:
    """
    Remove `pool` from the home and revoke its token; return whether the API revoked it (False: revoked already).

    The entry goes first, then `wait` (a running runner stops sending the token, `wait_dropped`), then the token is
    revoked: one invalid token refuses a runner's whole call, so revoking it first would refuse the runner's other
    pools until its next read. The token's variable leaves `.env` once the API no longer takes it.
    """
    data = home.read()
    entries = home.entries(data)
    entry = _find(entries, pool)
    if entry is None:
        msg = f"this runner does not serve {pool} (`fact runner status`)"
        raise HomeError(msg)
    token, api, name = home.token(entry), (data.get("api") or {}).get("url"), entry.get("token_env")
    entries.remove(entry)
    home.write(data)
    revoked = False
    if token is not None and api:
        wait()
        try:
            revoked = revoke(api, token)
        except HomeError as exc:
            msg = f"{exc}; {pool} is left, its token kept in {home.dotenv} as {name}: remove the runner in its Settings"
            raise HomeError(msg) from exc
    if name:
        home.set_env(name, None)
    return revoked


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


def status_lines(home: Home, now: datetime | None = None, *, service: ServiceState | None = None) -> list[str]:
    """Return what `fact runner status` prints: the home, the service, whether a runner runs, and each pool."""
    data = home.read()
    entries = home.entries(data)
    running = runner_running(home.folder)
    lines = [
        f"Runner home: {home.folder}",
        f"API: {(data.get('api') or {}).get('url') or 'none'}",
        *([f"Service: {service}"] if service is not None else []),
        f"Runner: {'running' if running else 'not running'}",
    ]
    if not entries:
        return [*lines, "No pool: `fact runner join --api <url> --pool <project>/<pool> --token <token>`"]
    beats = heartbeats(home.folder, now or datetime.now(UTC)) if running else []
    for entry in entries:
        pool = entry.get("pool", "?")
        seen = [p for b in beats if b.get("ok") for p in b.get("pools", []) if p.get("pool") == pool]
        slots = seen[0]["slots"] if seen else entry.get("slots") or 1
        runs = sorted({r for p in seen for r in p.get("runs", [])})
        lines.append(
            f"{pool}: {'connected' if seen else 'not connected'}, {entry.get('type', 'docker')}, {slots} slot(s), "
            f"{len(runs)} run(s){': ' + ', '.join(runs) if runs else ''}"
        )
        if home.token(entry) is None:
            lines.append(f"  no token: {entry.get('token_env') or 'token_env'} is not in {home.dotenv}")
        if missing := sorted({s for p in seen[:1] for s in p.get("missing_secrets", [])}):
            target = pool_env_file(home.folder, pool)
            lines.append(f"  missing secret(s) {', '.join(missing)}: add each to {home.dotenv} or {target}")
    return lines


def use_home(folder: Path) -> None:
    """Make this process's settings, and those of the processes it starts, the runner home's."""
    os.environ[CONFIG_VAR] = str(folder / CONFIG)
    os.environ[DATA_DIR_VAR] = str(folder)
    reset_settings()


def start_runner(folder: Path) -> None:
    """Start the runner on the home in the foreground, until Ctrl-C (`join --no-service`)."""
    from fact.cli.runner import run_runner  # noqa: PLC0415 - `fact.cli.runner` mounts these commands

    use_home(folder)
    typer.echo("Starting the runner in the foreground (Ctrl-C to stop).")
    run_runner()


def start_service(folder: Path) -> None:
    """Install the runner's user service when missing, then start it (`join`)."""
    service = SERVICE(folder)
    if not service.installed():
        service.install()
        typer.echo(f"Installed the runner's user service, which starts it at sign-in: {service.definition}")
    service.start()
    typer.echo(f"Started the runner's service; its output is in {folder / SERVICE_LOG}.")


def revoke_all(home: Home) -> list[str]:
    """
    Revoke every pool token the home holds and remove each revoked one (its entry and its variable).

    Every entry's token and every `FACT_POOL_TOKEN_<n>` left in `.env` (a `leave` that could not revoke keeps it).
    Return what could not be revoked, said to the person.
    """
    data = home.read()
    entries = home.entries(data)
    api = (data.get("api") or {}).get("url")
    held: dict[str, tuple[str, str]] = {}  # each token once: its variable and what it serves
    for entry in entries:
        if (token := home.token(entry)) is not None:
            held.setdefault(token, (entry["token_env"], entry.get("pool", "?")))
    for name, value in home.env().items():
        if name.startswith(TOKEN_VAR.format("")) and value:
            held.setdefault(value, (name, name))
    problems: list[str] = []
    for token, (name, label) in held.items():
        if not api:
            problems.append(f"{label}: no `api.url` in {home.config}, its token is not revoked")
            continue
        try:
            revoke(api, token)
        except HomeError as exc:
            problems.append(f"{label}: {exc}")
            continue
        typer.echo(f"Revoked the token of {label}.")
        entries[:] = [e for e in entries if e.get("token_env") != name]
        home.write(data)
        home.set_env(name, None)
    return problems


def _fail(exc: Exception) -> typer.Exit:
    typer.echo(f"error: {exc}", err=True)
    return typer.Exit(1)


def join(  # noqa: PLR0913 - its command-line options
    *,
    api: Annotated[str, typer.Option(help="The factory API's URL.")],
    pool: Annotated[str, typer.Option(help="The pool to join, <project>/<pool>.")],
    token: Annotated[str, typer.Option(help="The pool's token, from its project's Settings, Runners.")],
    run_type: Annotated[
        RunType | None, typer.Option("--type", help="How this machine runs the pool (default: docker).")
    ] = None,
    slots: Annotated[
        int | None, typer.Option(min=1, help="Runs of the pool at once on this machine (default 1).")
    ] = None,
    env_file: Annotated[
        Path | None, typer.Option(help="A file of secrets for this pool alone, copied to the pool's env file.")
    ] = None,
    no_service: Annotated[
        bool, typer.Option("--no-service", help="Run the runner in the foreground instead of as a user service.")
    ] = False,
) -> None:
    """
    Join a pool: add it to the runner home; a running runner takes it within a minute.

    Else the runner's user service is installed when missing and started (`--no-service`: the runner runs in the
    foreground, until Ctrl-C).
    """
    home = Home(runner_home())
    try:
        add_pool(home, api=api, pool=pool, token=token, run_type=run_type, slots=slots, env_file=env_file)
    except HomeError as exc:
        raise _fail(exc) from None
    running = runner_running(home.folder)
    typer.echo(f"Joined {pool}." + (" The runner takes it within a minute." if running else ""))
    for line in status_lines(home):
        typer.echo(line)
    if running:
        return
    if no_service:
        start_runner(home.folder)
        return
    try:
        start_service(home.folder)
    except ServiceError as exc:
        typer.echo(
            f"error: {exc}\nRun it in the foreground instead with `fact runner join ... --no-service`.", err=True
        )
        raise typer.Exit(1) from None


def leave(
    pool: Annotated[str, typer.Argument(help="The pool to leave, <project>/<pool>.")],
    *,
    force: Annotated[
        bool, typer.Option("--force", help="Leave even while the pool has runs going on: they fail.")
    ] = False,
) -> None:
    """
    Leave a pool: revoke its token and remove it from the runner home; a running runner drops it within a minute.

    A run going on reaches the API with its pool's token, so revoking it fails the run: `leave` refuses while the
    pool has runs, unless `--force`.
    """
    home = Home(runner_home())
    if runs := pool_runs(home.folder, pool):
        listed = f"{len(runs)} run(s) going on ({', '.join(runs)})"
        if not force:
            typer.echo(
                f"error: {pool} has {listed}: leaving revokes the token they reach the API with, so they would fail. "
                "Wait for them to end (`fact runner status`), or pass --force to end them.",
                err=True,
            )
            raise typer.Exit(1)
        typer.echo(f"Leaving {pool} ends its {listed}.")

    def wait() -> None:
        if runner_running(home.folder):
            typer.echo(f"Waiting for the runner to drop {pool} (within a minute or two)...")
            wait_dropped(home.folder, pool)

    try:
        revoked = remove_pool(home, pool, wait=wait)
    except HomeError as exc:
        raise _fail(exc) from None
    typer.echo(f"Left {pool}: its token is {'revoked' if revoked else 'no longer valid'}.")
    for line in status_lines(home):
        typer.echo(line)


def status() -> None:
    """Show the runner home: its service, each pool, connected or not, its slots and runs, and the secrets it lacks."""
    home = Home(runner_home())
    for line in status_lines(home, service=SERVICE(home.folder).state()):
        typer.echo(line)


def _installed_service() -> Service:
    service = SERVICE(runner_home())
    if not service.installed():
        typer.echo("error: the runner's user service is not installed: `fact runner service install`", err=True)
        raise typer.Exit(1)
    return service


def start() -> None:
    """Start the runner's user service now."""
    service = _installed_service()
    try:
        service.start()
    except ServiceError as exc:
        raise _fail(exc) from None
    typer.echo("Started the runner's service.")


def stop() -> None:
    """Stop the runner's user service now; it starts again at the next sign-in (`fact runner service uninstall`: never)."""
    service = _installed_service()
    try:
        service.stop()
    except ServiceError as exc:
        raise _fail(exc) from None
    typer.echo("Stopped the runner's service.")


def service_install() -> None:
    """Install the runner's user service: it starts the runner at sign-in and again whenever it exits."""
    service = SERVICE(runner_home())
    try:
        service.install()
    except ServiceError as exc:
        raise _fail(exc) from None
    typer.echo(f"Installed the runner's user service: {service.definition}. `fact runner start` starts it now.")


def service_uninstall() -> None:
    """Stop the runner's user service and remove it; the runner home and its pools stay."""
    service = SERVICE(runner_home())
    if not service.installed():
        typer.echo("The runner's user service is not installed.")
        return
    service.uninstall()
    typer.echo("Removed the runner's user service.")


def uninstall(
    *,
    yes: Annotated[bool, typer.Option("--yes", help="Delete the runner home without asking.")] = False,
    force: Annotated[
        bool, typer.Option("--force", help="Uninstall even while pools have runs going on: they fail.")
    ] = False,
) -> None:
    """
    Remove this machine's runner: stop and remove its service, revoke every pool token, delete the runner home.

    The home is deleted after asking; the last step, removing `fact` itself, is printed (a running program cannot
    delete itself on Windows).
    """
    home = Home(runner_home())
    entries = home.entries(home.read())
    runs = sorted({r for e in entries for r in pool_runs(home.folder, e.get("pool", ""))})
    if runs and not force:
        typer.echo(
            f"error: {len(runs)} run(s) going on ({', '.join(runs)}): revoking the tokens fails them. "
            "Wait for them to end (`fact runner status`), or pass --force to end them.",
            err=True,
        )
        raise typer.Exit(1)
    service = SERVICE(home.folder)
    if service.installed():
        service.uninstall()
        typer.echo("Stopped and removed the runner's user service.")
    if not wait_stopped(home.folder):
        typer.echo(
            f"error: a runner still runs on {home.folder} (in the foreground, or `fact dev`): stop it, then run "
            "`fact runner uninstall` again.",
            err=True,
        )
        raise typer.Exit(1)
    problems = revoke_all(home)
    for problem in problems:
        typer.echo(f"warning: {problem}; remove that runner in its project's Settings, Runners.", err=True)
    if home.folder.exists():
        if yes or typer.confirm(f"Delete the runner home {home.folder}, its settings, secrets and versions?"):
            shutil.rmtree(home.folder)
            typer.echo(f"Deleted {home.folder}.")
        else:
            typer.echo(f"Kept {home.folder}.")
    typer.echo("Last step, to remove fact itself: uv tool uninstall fact-cli")


def wait_stopped(folder: Path, *, timeout_s: float = STOP_WAIT_S) -> bool:
    """Return once no runner runs on `folder` (True), or False after `timeout_s`: a stopped service takes a moment."""
    deadline = time.monotonic() + timeout_s
    while runner_running(folder):
        if time.monotonic() >= deadline:
            return False
        time.sleep(LEAVE_POLL_S)
    return True
