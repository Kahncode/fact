"""
The files of a runner home (`fact.core.runner_home`): `fact.yaml`, `.env` and the pools' env files, read and written.

`fact runner` changes them for the person (`fact.cli.runner_home_commands`), and a running runner removes a pool whose
token is revoked (`fact.worker.revoked_pools`), so a pool leaves a home by one code for both (`remove_entry`,
`forget_token`): its entry, then its token's variable. Its env file and its own Codex login stay: a person gave them.
"""

import os
import re
from collections.abc import Collection
from pathlib import Path
from typing import Any

import yaml
from dotenv import dotenv_values
from fact.core.atomic_files import write_whole
from fact.core.runner_home import SERVICE_LOG
from fact.core.runner_settings import RunnerSettings
from pydantic import BaseModel, ValidationError

CONFIG = "fact.yaml"
DOTENV = ".env"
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
        lines = file.read_text(encoding="utf-8").splitlines() if file.is_file() else []
        pattern = re.compile(rf"^\s*(export\s+)?{re.escape(name)}\s*=")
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


def remove_entry(home: Home, data: dict[str, Any], entry: dict[str, Any]) -> None:
    """Remove `entry` from `data` and write it: a running runner serves its pool no more within a second."""
    home.entries(data).remove(entry)
    home.write(data)


def forget_token(home: Home, entry: dict[str, Any], token: str | None) -> None:
    """Remove the variable of a removed `entry`'s `token` from `.env`, unless another token took it meanwhile."""
    name = entry.get("token_env")
    if name and token is not None and home.env().get(name) == token:
        home.set_env(name, None)


def remove_refused(home: Home, pool: str, refused: Collection[str]) -> bool:
    """
    Remove `pool` from the home when the token it holds is one of the `refused`; return whether it did.

    A pool joined again meanwhile holds another token, and stays.
    """
    data = home.read()
    entry = find_entry(home.entries(data), pool)
    token = home.token(entry) if entry is not None else None
    if entry is None or token not in refused:
        return False
    remove_entry(home, data, entry)
    forget_token(home, entry, token)
    return True
