"""
The files of a runner home (`fact.core.runner_home`): `fact.yaml`, `.env` and the pools' env files, read and written.

`fact runner` changes them for the person (`fact.cli.runner_home_commands`), and a running runner removes a pool whose
token is revoked (`fact.worker.revoked_pools`), so a pool leaves a home by one code for both (`remove_entries`,
`forget_token`): its entry, then its token's variable. Its env file and its own Codex login stay: a person gave them.

Every edit, from its read to its last write, is made under the home's lock (`Home.editing`): two that overlap, from one
process or from two generations of the runner, would write back what the other removed.
"""

import os
import re
from collections.abc import Collection, Generator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import yaml
from dotenv import dotenv_values
from fact.core.atomic_files import write_whole
from fact.core.runner_home import SERVICE_LOG
from fact.core.runner_settings import RunnerSettings
from filelock import FileLock, Timeout
from pydantic import BaseModel, ValidationError

CONFIG = "fact.yaml"
DOTENV = ".env"
LOCK = ".runner-home.lock"  # in the home's `data_dir`
LOCK_WAIT_S = 10.0  # an edit takes milliseconds
TOKEN_VAR = "FACT_POOL_TOKEN_{}"  # noqa: S105 - the name of a variable, not a token


class HomeError(RuntimeError):
    """What the runner home cannot do, said to the person."""


class Home:
    """A runner home's files: `fact.yaml`, `.env` and the pools' env files (`fact dev`'s: `fact.core.dev_home_files`)."""

    dev = False
    configure = "fact runner configure"  # the command that changes it

    def __init__(self, folder: Path) -> None:
        self.folder = folder
        self.config, self.dotenv = folder / CONFIG, folder / DOTENV
        self.data_dir = folder  # its runner's lock and heartbeats
        self.logins = folder  # the harnesses' login files
        self.api: str | None = None  # known without `config`
        self.named = f"Runner home: {folder}"
        self.not_connected = f"See {folder / SERVICE_LOG}, then `fact runner status`."
        self._lock: FileLock | None = None

    @contextmanager
    def editing(self) -> Generator[None]:
        """
        Hold the home's lock: no other edit of its files, by this process or another, happens inside the block.

        An edit reads what it changes inside the block. The same `Home` may take it again inside.
        """
        if self._lock is None:
            self.data_dir.mkdir(parents=True, exist_ok=True)
            self._lock = FileLock(self.data_dir / LOCK, timeout=LOCK_WAIT_S)
        try:
            self._lock.acquire()
        except Timeout as exc:
            msg = f"another process is changing {self.folder} (the lock: {self.data_dir / LOCK}): try again"
            raise HomeError(msg) from exc
        try:
            yield
        finally:
            self._lock.release()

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
        with self.editing():
            write_whole(self.config, yaml.safe_dump(data, sort_keys=False))

    def reserve[Reserve: BaseModel](self, section: str, model: type[Reserve]) -> Reserve:
        """Return the usage reserve, a `model`, the `section` of an account sets (`claude`, `codex`), else the default."""
        try:
            return model.model_validate((self.read().get(section) or {}).get("reserve") or {})
        except ValidationError as exc:
            fields = ", ".join(f"`{name}`" for name in model.model_fields)
            msg = f"`{section}.reserve` in {self.config} takes {fields}, each a share from 0 to 1"
            raise HomeError(msg) from exc

    def entries(self, data: dict[str, Any]) -> list[dict[str, Any]]:
        """Return `runner.pools` of `data`, made a list in it."""
        runner = data.setdefault("runner", {})
        if not isinstance(runner, dict):
            msg = f"{self.config}: `runner` is not a mapping"
            raise HomeError(msg)
        return runner.setdefault("pools", [])

    def env(self, file: Path | None = None) -> dict[str, str]:
        """Return what `.env` sets, or another env `file`."""
        file = file or self.dotenv
        if not file.is_file():
            return {}
        return {k: v for k, v in dotenv_values(file).items() if v is not None}

    def set_env(self, name: str, value: str | None, file: Path | None = None) -> None:
        """Set `name` in `.env` or another env `file` (None: remove it), keeping every other line as written."""
        file = file or self.dotenv
        pattern = re.compile(rf"^\s*(export\s+)?{re.escape(name)}\s*=")
        with self.editing():
            lines = file.read_text(encoding="utf-8").splitlines() if file.is_file() else []
            kept = [line for line in lines if not pattern.match(line)]
            if value is not None:
                kept.append(f"{name}={value}")
            write_whole(file, "".join(f"{line}\n" for line in kept), private=True)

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


def find_entry(entries: list[dict[str, Any]], pool: str) -> dict[str, Any] | None:
    return next((e for e in entries if e.get("pool") == pool), None)


def remove_entries(home: Home, data: dict[str, Any], gone: list[dict[str, Any]]) -> None:
    """Remove the entries `gone` from `data` and write it: a running runner serves their pools no more within a second."""
    entries = home.entries(data)
    entries[:] = [entry for entry in entries if entry not in gone]
    home.write(data)


def forget_token(home: Home, entry: dict[str, Any], token: str | None) -> None:
    """Remove the variable of a removed `entry`'s `token` from `.env`, unless another token took it meanwhile."""
    name = entry.get("token_env")
    with home.editing():
        if name and token is not None and home.env().get(name) == token:
            home.set_env(name, None)


def remove_refused(home: Home, pools: Collection[str], refused: Collection[str]) -> list[str]:
    """
    Remove from the home, in one edit, each of `pools` whose token there is one of the `refused`; return those removed.

    A pool joined again meanwhile holds another token, and stays.
    """
    with home.editing():
        data = home.read()
        held = [(entry, home.token(entry)) for entry in home.entries(data) if entry.get("pool") in pools]
        gone = [(entry, token) for entry, token in held if token in refused]
        if gone:
            remove_entries(home, data, [entry for entry, _ in gone])
        for entry, token in gone:
            forget_token(home, entry, token)
    return [entry["pool"] for entry, _ in gone]
