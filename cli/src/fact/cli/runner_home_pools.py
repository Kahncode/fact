"""Join and leave a pool in the runner home: its token checked and revoked through the API, its entry and its token."""

import shutil
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx
import typer
from fact.cli.api_client import HTTP_TIMEOUT_S
from fact.cli.codex_login import use_shared
from fact.cli.harness_setup import CODEX_KEY
from fact.cli.public_temporal import UnreachableError, check_reachable, read_public
from fact.cli.runner_home import TOKEN_VAR, Home, HomeError
from fact.core.api_paths import API_PREFIX
from fact.core.pools import pool_owner
from fact.core.runner_auth import MACHINE_HEADER, POOL_TOKENS_HEADER, default_machine_id
from fact.core.runner_home import pool_env_file
from fact.core.runner_settings import DOCKER_ONLY_FIELDS, RunnerPool, RunType
from fact.core.settings_sections import ClaudeReserve, CodexReserve
from pydantic import ValidationError

TRANSPORT: httpx.BaseTransport | None = None  # tests put a stand-in API here


def _find(entries: list[dict[str, Any]], pool: str) -> dict[str, Any] | None:
    return next((e for e in entries if e.get("pool") == pool), None)


def _client(api: str, token: str) -> httpx.Client:
    headers = {"Authorization": f"Bearer {token}", MACHINE_HEADER: default_machine_id()}
    return httpx.Client(base_url=api.rstrip("/"), headers=headers, timeout=HTTP_TIMEOUT_S, transport=TRANSPORT)


def check_token(api: str, pool: str, token: str) -> None:
    """
    Raise `HomeError` unless the API takes `token` as a pool token of `pool`'s project (`GET /api/v1/runner/projects`).

    The API gives a runner nothing of its pools (`docs/spec/runner-pools.md`, A runner decides how it runs a pool): the
    projects its token reaches, a paused one with nothing open included, say the token is a pool token, of that project's. Which pool of its
    project the token is of, the API does not say: a token of another pool of the same project passes here, and the runner's
    calls are refused once it serves it.
    """
    try:
        with _client(api, token) as http:
            response = http.get(f"{API_PREFIX}/runner/projects", params={"include_quiet": True})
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
    if owner not in {str(p.get("name")) for p in response.json()}:
        msg = f"this token is not a token of {pool}: make one in that project's Settings, Runners"
        raise HomeError(msg)


def check_temporal(api: str, token: str) -> None:
    """Raise `HomeError` unless this machine reaches the Temporal the API gives its runners (none: nothing to check)."""
    try:
        with _client(api, token) as http:
            public = read_public(http)
        if public is not None:
            check_reachable(public)
    except (httpx.HTTPError, ValueError) as exc:
        msg = f"the API at {api} did not say where Temporal is: {exc}"
        raise HomeError(msg) from exc
    except UnreachableError as exc:
        raise HomeError(str(exc)) from exc


def tell_stopped(home: Home) -> bool:
    """Tell the API this machine's runner stopped, so it shows disconnected at once; return whether it heard."""
    data = home.read()
    api = (data.get("api") or {}).get("url")
    tokens = [t for e in home.entries(data) if (t := home.token(e)) is not None]
    if not api or not tokens:
        return False
    try:
        with _client(api, tokens[0]) as http:
            others = {POOL_TOKENS_HEADER: ",".join(tokens[1:])} if tokens[1:] else {}
            return http.delete(f"{API_PREFIX}/runner/heartbeat", headers=others).is_success
    except httpx.HTTPError:
        return False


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


def check_join(home: Home, *, api: str, pool: str, token: str) -> None:
    """Raise `HomeError` unless `pool` can join: named right, its token taken by the home's API, Temporal in reach."""
    try:
        RunnerPool(pool=pool)
    except ValidationError as exc:
        msg = f"--pool names a pool as <project>/<pool>, not {pool!r}"
        raise HomeError(msg) from exc
    data = home.read()
    current = (data.get("api") or {}).get("url")
    if current and current.rstrip("/") != api.rstrip("/") and any(e.get("pool") != pool for e in home.entries(data)):
        msg = f"this runner serves the API at {current}: one runner home joins one factory"
        raise HomeError(msg)
    check_token(api, pool, token)
    if "address" not in (data.get("temporal") or {}):  # else the home names its own
        check_temporal(api, token)


@dataclass(frozen=True)
class Machine:
    """
    What the machine sets for every pool it serves: its slots and the harnesses it runs, by name (None: as it is).

    `reserves`: the usage reserve of each account given, by its settings section (`claude`, `codex`).
    """

    slots: int | None = None
    harnesses: list[str] | None = None
    reserves: Mapping[str, ClaudeReserve | CodexReserve] = field(default_factory=dict)


def add_pool(  # noqa: PLR0913 - what `join` takes
    home: Home,
    *,
    api: str,
    pool: str,
    token: str,
    run_type: RunType | None = None,
    machine: Machine | None = None,
    env_file: Path | None = None,
) -> None:
    """Add a pool `check_join` took to the home, or replace its entry and token: token in `.env`, entry in `fact.yaml`."""
    data = home.read()
    old = _find(home.entries(data), pool)
    name = (old or {}).get("token_env") or home.free_token_var(data)
    if env_file is not None:
        copy_env_file(home, pool, env_file)
    home.set_env(name, token)  # before the entry: a runner reading the entry finds its token
    data.setdefault("api", {})["url"] = api.rstrip("/")
    _put_entry(home, data, {"pool": pool, "token_env": name}, run_type, old)
    _put_machine(data, machine or Machine())
    home.write(data)


def copy_env_file(home: Home, pool: str, env_file: Path) -> None:
    """Copy `env_file` as the pool's own file of secrets."""
    if not env_file.is_file():
        msg = f"--env-file {env_file} is not a file"
        raise HomeError(msg)
    target = pool_env_file(home.folder, pool)
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(env_file, target)
    if not home.env(target).get(CODEX_KEY):  # the key the file before may have set is gone
        use_shared(pool)


def _put_entry(
    home: Home, data: dict[str, Any], entry: dict[str, Any], run_type: RunType | None, old: dict[str, Any] | None
) -> None:
    """Put the pool's entry in `data`, in its old one's place, keeping the sandbox limits written by hand there."""
    entries = home.entries(data)
    if run_type is not None:
        entry["type"] = run_type
    if old is None:
        entries.append(entry)
        return
    if (run_type or "docker") == "docker":
        entry |= {k: v for k, v in old.items() if k in DOCKER_ONLY_FIELDS}
    entries[entries.index(old)] = entry


def _put_machine(data: dict[str, Any], machine: Machine) -> None:
    given = {k: v for k, v in (("slots", machine.slots), ("harnesses", machine.harnesses)) if v is not None}
    data["runner"] = {**given, **{k: v for k, v in data["runner"].items() if k not in given}}
    for section, reserve in machine.reserves.items():
        data[section] = {**(data.get(section) or {}), "reserve": reserve.model_dump()}


def change_pool(home: Home, pool: str | None, *, run_type: RunType | None, machine: Machine) -> None:
    """Change how this machine runs a joined `pool` (None: as it is), and what it sets for every pool."""
    data = home.read()
    entries = home.entries(data)
    if pool is not None and run_type is not None:
        old = _find(entries, pool)
        if old is None:
            msg = f"this runner does not serve {pool} (`fact runner status`)"
            raise HomeError(msg)
        _put_entry(home, data, {k: v for k, v in old.items() if k in {"pool", "token_env"}}, run_type, old)
    _put_machine(data, machine)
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
