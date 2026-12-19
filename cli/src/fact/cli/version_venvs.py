"""
The fact versions an installed `fact runner` runs: a venv each, holding only fact-cli, -worker, -sdk and -core.

A runner installed with uv (`fact-cli` alone, no checkout of fact) needs no checkout
(`docs/spec/connecting-a-runner.md`, Connecting a runner): each version it follows is installed with uv from fact's
repository (`upgrade.repository`) at that version's SHA, as `<pkg> @ git+<repository>@<sha>#subdirectory=<dir>`, into
`<data_dir>/versions/<sha>/.venv`; no clone, no `uv sync` of the workspace, no `fact-api`, UI or LFS files. The folder
is named by the whole SHA uv installed (read from the packages' `direct_url.json`), so a version the API knows by its
build id's 12 characters is found again under it. It is installed into a `.installing-<sha>` folder first and renamed
once complete, so a half-installed venv is never taken for a version. `<data_dir>/versions/current` names the version
the runner follows now: the installed `fact` is a thin launcher that runs `fact runner` from that venv
(`fact.cli.relaunch`), so the runner never waits
for it to be upgraded (`fact runner update`, `fact.cli.runner_update`, does that for the commands a person types).

uv installs them with a cache of fact's own (`fact.cli.version_cache`), which keeps what it holds per commit bounded.
A version found or installed is touched, so a cleanup that runs meanwhile takes it for one in use (`fact.cli.leftovers`,
which removes a drained version's venv once its workers have exited). A venv of packages serves the factory project (`_factory`) too: its worker
fetches `factory/.fact` at the version's SHA (`fact.worker.factory_loader`).
"""

import json
import os
import re
import sys
from pathlib import Path

from fact.cli.removal import delete
from fact.cli.use import PinError, _run, venv_python
from fact.cli.version_cache import CACHE_SUBDIR
from fact.core.settings import Settings

VERSIONS_SUBDIR = "versions"
CURRENT_FILE = "current"
STAGING_PREFIX = ".installing-"
# each package a runner needs, with its folder in fact's repository: never `fact-api`, the UI or the harness
PACKAGES = {"fact-cli": "cli", "fact-worker": "worker", "fact-sdk": "sdk", "fact-core": "core"}
DIST = "fact_cli"  # the distribution whose `direct_url.json` says which commit was installed
MARKER = Path("fact") / "cli" / "version_venvs.py"  # a version whose CLI holds this module runs `--in-version`
INSTALL_TIMEOUT_S = 900.0
_SHA = re.compile(r"^[0-9a-f]{40}$")
_PREFIX = re.compile(r"^[0-9a-f]{7,40}$")


def versions_dir(settings: Settings) -> Path:
    return settings.data_dir / VERSIONS_SUBDIR


def version_dir(settings: Settings, sha: str) -> Path:
    """Return the folder of version `sha` (whole): its `.venv` is where `venv_python` looks."""
    return versions_dir(settings) / sha


def ready(version: Path) -> bool:
    return venv_python(version).exists()


def requirements(repository: str, sha: str) -> list[str]:
    """Return the four packages at `sha` of fact's repository, as uv installs them from git."""
    return [f"{name} @ git+{repository}@{sha}#subdirectory={folder}" for name, folder in PACKAGES.items()]


def venv_argv(uv: str, venv: Path) -> list[str]:
    python = f"{sys.version_info.major}.{sys.version_info.minor}"  # the launcher's: it runs fact-cli already
    return [uv, "venv", "--quiet", "--relocatable", "--python", python, str(venv)]


def install_argv(uv: str, python: Path, repository: str, sha: str, cache: Path) -> list[str]:
    pkgs = requirements(repository, sha)
    return [uv, "pip", "install", "--quiet", "--cache-dir", str(cache), "--python", str(python), *pkgs]


def cache_dir(settings: Settings) -> Path:
    """Return the uv cache the versions are installed with (`fact.cli.version_cache`)."""
    return versions_dir(settings) / CACHE_SUBDIR


def site_packages(version: Path) -> list[Path]:
    """Return the venv's `site-packages` folders (`Lib/site-packages` on Windows, `lib/python*/site-packages` else)."""
    venv = version / ".venv"
    return [*venv.glob("Lib/site-packages"), *venv.glob("lib/python*/site-packages")]


def installed_commit(version: Path) -> str:
    """Return the whole SHA uv installed `fact-cli` at (PEP 610's `direct_url.json`); `PinError` when it says none."""
    for folder in site_packages(version):
        for record in folder.glob(f"{DIST}-*.dist-info/direct_url.json"):
            try:
                commit = json.loads(record.read_text(encoding="utf-8"))["vcs_info"]["commit_id"]
            except (OSError, ValueError, KeyError, TypeError) as exc:
                msg = f"cannot read the installed commit from {record}: {exc}"
                raise PinError(msg) from exc
            if isinstance(commit, str) and _SHA.match(commit):
                return commit
    msg = f"no installed fact-cli commit in {version}"
    raise PinError(msg)


def runs_in_version(version: Path) -> bool:
    """Return whether the version's CLI can run `fact runner --in-version` (it holds this module)."""
    return any((folder / MARKER).is_file() for folder in site_packages(version))


def find(settings: Settings, sha: str) -> Path | None:
    """Return the installed version `sha` names (whole, or its first characters), or None."""
    root = versions_dir(settings)
    if not root.is_dir():
        return None
    return next((p for p in sorted(root.iterdir()) if _SHA.match(p.name) and p.name.startswith(sha) and ready(p)), None)


def install(settings: Settings, sha: str, uv: str) -> Path:
    """Install version `sha` (whole, or the 12 characters of a build id) unless it is already; return its folder."""
    if not _PREFIX.match(sha):
        msg = f"invalid factory SHA {sha!r}"
        raise PinError(msg)
    if (found := find(settings, sha)) is not None:
        return in_use(found)  # installed before: a restart, a version the API lists twice, or a rollback
    root = versions_dir(settings)
    root.mkdir(parents=True, exist_ok=True)
    staging = root / f"{STAGING_PREFIX}{sha}"
    if (error := delete(staging)) is not None:  # a half install a stopped runner left
        msg = f"cannot remove {staging}: {error}"
        raise PinError(msg)
    _run(venv_argv(uv, staging / ".venv"), root)
    argv = install_argv(uv, venv_python(staging), settings.upgrade.repository, sha, cache_dir(settings))
    _run(argv, root, timeout=INSTALL_TIMEOUT_S)
    target = version_dir(settings, installed_commit(staging))
    if ready(target):  # the same commit, installed under another name of it meanwhile
        delete(staging)
        return in_use(target)
    delete(target)
    staging.rename(target)
    return in_use(target)


def in_use(version: Path) -> Path:
    """Touch a version about to run, so a cleanup keeps it until a generation names it (`fact.cli.leftovers`)."""
    os.utime(version)
    return version


def current_file(settings: Settings) -> Path:
    return versions_dir(settings) / CURRENT_FILE


def set_current(settings: Settings, sha: str) -> None:
    current_file(settings).write_text(f"{sha}\n", encoding="utf-8", newline="\n")


def current_version(settings: Settings) -> Path:
    """Return the version `versions/current` names; `PinError` while there is none installed."""
    file = current_file(settings)
    sha = file.read_text(encoding="utf-8").strip() if file.is_file() else ""
    version = version_dir(settings, sha)
    if not _SHA.match(sha) or not ready(version):
        msg = f"no fact version installed at {file}"
        raise PinError(msg)
    return version
