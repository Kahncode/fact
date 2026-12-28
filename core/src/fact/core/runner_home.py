"""
The runner home: where a machine's runner keeps its settings, its secrets and its versions.

It is the platform's user data folder (`%LOCALAPPDATA%/fact` on Windows, `~/Library/Application Support/fact` on
macOS, `$XDG_DATA_HOME/fact` else `~/.local/share/fact` elsewhere); `FACT_DATA_DIR` overrides it, and the runner's
`data_dir` is that same folder (`docs/spec/connecting-a-runner.md`, Connecting a runner). It holds:

- `fact.yaml`: `api.url` and `runner.pools`, each entry the pool `<project>/<pool>`, its slots, the variable holding
  its token (`token_env`), how the runner runs it (`type`) and its sandbox limits; never a token value;
- `.env`: the pool tokens (`FACT_POOL_TOKEN_<n>`) and the secrets every pool shares;
- `pools/<project>.<pool>.env` (optional): any key it sets wins over `.env` for that pool alone;
- a harness's login file in a folder of its own, `codex/auth.json`, which a session's CLI refreshes in place, or for one
  pool alone `pools/<project>.<pool>/codex/auth.json` (`login_files`, `held_login`); a pool that signs in with its own
  API key holds `shared-login-unused` there instead (`shared_login_unused`).

Both files are read through `Settings` (`fact.core.settings.config_file`: an installed `fact` reads this `fact.yaml`)
and read again by the runner within a second of a change (it looks at their times every second, and reads them every
minute whatever they say), so a pool joined or left needs no restart (`fact runner join`, `leave`).
"""

import os
import sys
from pathlib import Path

from fact.core.pools import pool_slug

DATA_DIR_VAR = "FACT_DATA_DIR"
APP_FOLDER = "fact"
POOLS_DIR = "pools"  # `pools/<project>.<pool>.env`, beside `fact.yaml`
# in `data_dir`, `<generation, or SOURCE_OWNER>-<project>.<pool>.json`: the workspaces each runner process holds
SLOTS_SUBDIR = "run/slots"
SOURCE_OWNER = "source"  # a runner process of no generation, run from the source tree
SERVICE_LOG = "run/runner-service.log"  # in the runner home: the output of the runner's user service
HEARTBEATS_SUBDIR = "run/heartbeats"  # in `data_dir`, `<generation>.json`: each runner process's last heartbeat


def platform_data_dir() -> Path:
    """Return the platform's user data folder for fact, without `FACT_DATA_DIR`."""
    if sys.platform == "win32":
        local = os.environ.get("LOCALAPPDATA")
        base = Path(local) if local else Path.home() / "AppData" / "Local"
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    else:
        xdg = os.environ.get("XDG_DATA_HOME")
        base = Path(xdg) if xdg else Path.home() / ".local" / "share"
    return base / APP_FOLDER


def runner_home() -> Path:
    """Return the runner home: `FACT_DATA_DIR` when set, else the platform's user data folder."""
    override = os.environ.get(DATA_DIR_VAR)
    return Path(override).expanduser() if override else platform_data_dir()


def pool_env_file(folder: Path, pool: str) -> Path:
    """Return the env file of `pool` (`<project>/<pool>`) in `folder` (the one holding `fact.yaml`)."""
    return folder / POOLS_DIR / f"{pool_slug(pool)}.env"


def login_files(login_file: str, pool: str | None = None) -> list[Path]:
    """Return where the runner home may hold `login_file` (`codex/auth.json`), the one of `pool` alone first."""
    home = runner_home()
    own = [home / POOLS_DIR / pool_slug(pool) / login_file] if pool else []
    return [*own, home / login_file]


def shared_login_unused(login_file: str, pool: str) -> Path:
    """
    Return the file whose presence keeps `pool` from the machine's `login_file`, so its own API key signs it in.

    A file of its own, not an empty login: a CLI refreshing its login may leave that one empty for a moment.
    """
    return login_files(login_file, pool)[0].with_name("shared-login-unused")


def held_login(pool: str | None, login_file: str) -> Path | None:
    """Return the `login_file` that signs a session of `pool` in, its own or the machine's, read now; None: neither."""
    *own, shared = login_files(login_file, pool)
    if own and own[0].is_file():
        return own[0]
    if pool and shared_login_unused(login_file, pool).is_file():
        return None
    return shared if shared.is_file() else None
