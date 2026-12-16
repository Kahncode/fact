"""Join and leave a pool in the runner home: its token checked and revoked through the API, its entry and its token."""

import shutil
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx
import typer
from fact.cli.api_client import HTTP_TIMEOUT_S
from fact.cli.public_temporal import UnreachableError, check_reachable, read_public
from fact.cli.runner_home import TOKEN_VAR, Home, HomeError
from fact.core.factory_project import is_factory
from fact.core.pools import pool_owner
from fact.core.runner_auth import MACHINE_HEADER, default_machine_id
from fact.core.runner_home import pool_env_file
from fact.core.runner_settings import DOCKER_ONLY_FIELDS, RunnerPool, RunType
from pydantic import ValidationError

API_PREFIX = "/api/v1"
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
    if "address" not in (data.get("temporal") or {}):  # else the home names its own
        check_temporal(api, token)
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
