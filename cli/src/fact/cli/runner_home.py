"""The runner home's files: `fact.yaml`, `.env` and the pools' env files (`fact.cli.runner_home_commands`)."""

import os
import re
from pathlib import Path
from typing import Any

import yaml
from dotenv import dotenv_values
from fact.core.runner_home import DATA_DIR_VAR
from fact.core.runner_settings import RunnerSettings
from fact.core.settings import CONFIG_VAR, reset_settings

CONFIG = "fact.yaml"
DOTENV = ".env"
TOKEN_VAR = "FACT_POOL_TOKEN_{}"  # noqa: S105 - the name of a variable, not a token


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
        file.parent.mkdir(parents=True, exist_ok=True)
        _replace(file, "".join(f"{line}\n" for line in kept), private=True)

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


def _replace(path: Path, text: str, *, private: bool = False) -> None:
    """Write `path` through a temporary file, so a runner reading it never sees half of it; `private`: its owner's only."""
    temporary = path.with_name(f".{path.name}.tmp")
    if private and os.name != "nt":  # before the secrets are in it
        temporary.touch(mode=0o600)
        temporary.chmod(0o600)
    temporary.write_text(text, encoding="utf-8")
    temporary.replace(path)


def use_home(folder: Path) -> None:
    """Make this process's settings, and those of the processes it starts, the runner home's."""
    os.environ[CONFIG_VAR] = str(folder / CONFIG)
    os.environ[DATA_DIR_VAR] = str(folder)
    reset_settings()
