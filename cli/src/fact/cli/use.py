"""
`fact use <ref>`: pin the factory version that `fact dev --pinned` runs from.

Fetch the factory repository (the source tree this CLI runs from), resolve `<ref>` (`origin/<ref>` first), check that
SHA out as a detached worktree at `pinned_dir/factory/<sha>` with its git LFS files, copy the source tree's git-ignored
`.env` and `fact.local.yaml` into it, `uv sync --locked` in it, build its UI (`pnpm install --frozen-lockfile` and `pnpm build` in `web/`,
which the API then serves from `web/dist`), and write the SHA to `pinned_dir/current`. The pinned checkout is then self-contained: it
reads its own committed `fact.yaml`, so config always matches the code that reads it. Agents never work there: their
worktrees live under `workspaces_dir`.
"""

import os
import re
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path
from typing import Annotated

import typer
from fact.cli.removal import make_writable_and_retry
from fact.core.atomic_files import write_whole
from fact.core.pins import CURRENT_FILE, FACTORY_SUBDIR
from fact.core.settings import REPO_ROOT, Settings, get_settings

DOTENV = ".env"
LOCAL_CONFIG = "fact.local.yaml"  # this machine's own settings
_SHA = re.compile(r"^[0-9a-f]{40}$")
FETCH_TIMEOUT_S = 120.0
# never wait on a credential prompt (terminal or Git Credential Manager's window): fail, and the caller retries
NO_PROMPT = {"GIT_TERMINAL_PROMPT": "0", "GCM_INTERACTIVE": "never"}


class PinError(RuntimeError):
    pass


def current_file(settings: Settings) -> Path:
    return settings.pinned_dir / CURRENT_FILE


def factory_checkout(settings: Settings, sha: str) -> Path:
    return settings.pinned_dir / FACTORY_SUBDIR / sha


def venv_python(checkout: Path) -> Path:
    """Return the Python of a checkout's `.venv`, which `fact use` builds with `uv sync`."""
    return checkout / ".venv" / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")


def current_pin(settings: Settings) -> Path:
    """Return the checkout named by `pinned_dir/current`; raise if there is none."""
    file = current_file(settings)
    sha = file.read_text(encoding="utf-8").strip() if file.is_file() else ""
    if not _SHA.match(sha):
        msg = f"nothing pinned at {file}; pin a version with `fact use <ref>`"
        raise PinError(msg)
    checkout = factory_checkout(settings, sha)
    if not (checkout / "pyproject.toml").is_file():
        msg = f"pinned {sha} is missing at {checkout}; pin it again with `fact use <ref>`"
        raise PinError(msg)
    return checkout


PNPM_MISSING = (
    "`pnpm` is not on PATH: install Node.js 22 or later, then run `corepack enable`"
    " (Node.js 25 and later no longer bundle corepack: run `npm install -g corepack` first)"
)


def fetch_argv() -> list[str]:
    return ["git", "fetch", "--prune", "origin"]


def worktree_add_argv(checkout: Path, sha: str) -> list[str]:
    return ["git", "worktree", "add", "--detach", str(checkout), sha]


def sync_argv(uv: str) -> list[str]:
    return [uv, "sync", "--locked"]


def web_install_argv(pnpm: str) -> list[str]:
    return [pnpm, "install", "--frozen-lockfile"]


def web_build_argvs(pnpm: str) -> list[list[str]]:
    return [web_install_argv(pnpm), [pnpm, "build"]]


def install_web(web: Path, pnpm: str) -> None:
    """Install `web`'s packages from its lockfile; `PinError` saying why when pnpm fails (a no-op when current)."""
    _run(web_install_argv(pnpm), web)


def find_pnpm() -> str:
    """Return the `pnpm` on PATH; `PinError` saying how to get it when there is none."""
    pnpm = shutil.which("pnpm")
    if pnpm is None:
        msg = f"{PNPM_MISSING} (it builds the UI)"
        raise PinError(msg)
    return pnpm


def require_lfs(repo: Path) -> None:
    """Raise `PinError` saying how to get git LFS when `git lfs` does not run (the factory's assets are in LFS)."""
    try:
        _run(["git", "lfs", "version"], repo)
    except PinError as exc:
        msg = f"git LFS is missing: install it from https://git-lfs.com, then run `git lfs install` ({exc})"
        raise PinError(msg) from exc


def _run(argv: list[str], cwd: Path, timeout: float | None = None) -> str:
    try:
        result = subprocess.run(  # noqa: S603
            argv,
            cwd=cwd,
            capture_output=True,
            stdin=subprocess.DEVNULL,
            env={**os.environ, **NO_PROMPT},
            text=True,
            encoding="utf-8",
            check=False,
            timeout=timeout,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:  # a missing git or uv, or a fetch that hangs
        msg = f"{' '.join(argv)} failed in {cwd}: {exc}"
        raise PinError(msg) from exc
    if result.returncode != 0:
        msg = f"{' '.join(argv)} failed ({result.returncode}) in {cwd}: {(result.stderr or result.stdout).strip()}"
        raise PinError(msg)
    return result.stdout.strip()


def _try(argv: list[str], cwd: Path) -> str | None:
    try:
        return _run(argv, cwd)
    except PinError:
        return None


def resolve_ref(repo: Path, ref: str) -> str:
    """Return the commit SHA of `origin/<ref>`, else of `<ref>` itself (`HEAD` is always the local one)."""
    if ref.startswith("-") or not ref.strip():
        msg = f"invalid ref {ref!r}"
        raise PinError(msg)
    candidates = [ref] if ref == "HEAD" else [f"refs/remotes/origin/{ref}", ref]  # HEAD: what is checked out here
    for candidate in candidates:
        sha = _try(["git", "rev-parse", "--verify", "--quiet", f"{candidate}^{{commit}}"], repo)
        if sha and _SHA.match(sha):
            return sha
    msg = f"cannot resolve {ref!r} in {repo}"
    raise PinError(msg)


def _checkout(repo: Path, checkout: Path, sha: str) -> None:
    """Create the detached worktree at `checkout`, or keep it when it is already at `sha`."""
    if (checkout / ".git").exists() and _try(["git", "rev-parse", "HEAD"], checkout) == sha:
        return
    if checkout.exists():
        try:
            shutil.rmtree(checkout, onexc=make_writable_and_retry)
        except OSError as exc:
            msg = f"cannot remove stale checkout {checkout}: {exc}; stop `fact dev --pinned` and retry"
            raise PinError(msg) from exc
    _run(["git", "worktree", "prune"], repo)
    checkout.parent.mkdir(parents=True, exist_ok=True)
    _run(worktree_add_argv(checkout, sha), repo)


def fetch_lfs(checkout: Path) -> None:
    """Replace the LFS pointers left in the checkout by their files; on a kept checkout too, as a pull failed before."""
    _run(["git", "lfs", "install", "--local"], checkout)  # the filters, even where `git lfs install` never ran
    _run(["git", "lfs", "pull"], checkout, timeout=FETCH_TIMEOUT_S)


def build_web(checkout: Path, pnpm: str) -> None:
    """Build the checkout's UI into `web/dist`, which its API serves; a version without `web/` has none."""
    web = checkout / "web"
    if not (web / "package.json").is_file():
        return
    for argv in web_build_argvs(pnpm):
        _run(argv, web)


def latest(ref: str, repo: Path = REPO_ROOT) -> str:
    """Fetch `origin` and return the SHA `ref` names now."""
    _run(fetch_argv(), repo, timeout=FETCH_TIMEOUT_S)
    return resolve_ref(repo, ref)


def fact_version(sha: str, repo: Path = REPO_ROOT) -> str:
    """Return the fact version (the root `pyproject.toml`'s) at commit `sha`, read with `git show`, no checkout."""
    text = _run(["git", "show", f"{sha}:pyproject.toml"], repo)
    try:
        version = tomllib.loads(text)["project"]["version"]
    except (tomllib.TOMLDecodeError, KeyError, TypeError) as exc:
        msg = f"no fact version in pyproject.toml at {sha}: {exc}"
        raise PinError(msg) from exc
    if not isinstance(version, str):
        msg = f"no fact version in pyproject.toml at {sha}: {version!r}"
        raise PinError(msg)
    return version


def changed(repo: Path, old: str, new: str, paths: list[str]) -> bool:
    """Return whether any of `paths` differs between commits `old` and `new` (both fetched into `repo`)."""
    try:
        _run(["git", "diff", "--quiet", old, new, "--", *paths], repo)
    except PinError:  # exit code 1: they differ; anything else (an unknown commit) counts as changed too
        return True
    return False


def copy_secrets(repo: Path, checkout: Path) -> None:
    """
    Copy `repo`'s git-ignored `.env` and `fact.local.yaml` into `checkout`, on every pin; one it lacks is left alone.

    Each whole, as a runner reads them again while it runs; `.env` first, so a pool's token is there before its entry.
    """
    for name in (DOTENV, LOCAL_CONFIG):
        source = repo / name
        if source.is_file():
            write_whole(checkout / name, source.read_bytes(), private=name == DOTENV)


def copy_to_pins(settings: Settings, repo: Path) -> None:
    """Copy `repo`'s `.env` and `fact.local.yaml` into every pin, so a change reaches the versions running now."""
    for marker in (settings.pinned_dir / FACTORY_SUBDIR).glob("*/pyproject.toml"):
        copy_secrets(repo, marker.parent)


def prepare(settings: Settings, ref: str, uv: str, repo: Path = REPO_ROOT) -> Path:
    """Fetch, check `ref` out under `pinned_dir/factory/<sha>`, sync and build it, leaving `current` alone; return it."""
    require_lfs(repo)  # the tools first, so a missing one fails before anything is fetched
    pnpm = find_pnpm()
    sha = latest(ref, repo)
    checkout = factory_checkout(settings, sha)
    _checkout(repo, checkout, sha)
    fetch_lfs(checkout)
    copy_secrets(repo, checkout)
    _run(sync_argv(uv), checkout)
    build_web(checkout, pnpm)
    return checkout


def set_current(settings: Settings, sha: str) -> None:
    write_whole(current_file(settings), f"{sha}\n".encode())


def pin(settings: Settings, ref: str, uv: str, repo: Path = REPO_ROOT) -> Path:
    """Prepare `ref`'s checkout and point `current` at it; return the checkout."""
    checkout = prepare(settings, ref, uv, repo)
    set_current(settings, checkout.name)
    return checkout


def use(
    ref: Annotated[str, typer.Argument(help="Branch, tag or SHA; `origin/<ref>` wins after the fetch.")],
) -> None:
    """Pin the factory at <ref> for `fact dev --pinned` to run from."""
    uv = shutil.which("uv")
    if uv is None:
        typer.echo("error: `uv` is not on PATH", err=True)
        raise typer.Exit(1)
    try:
        checkout = pin(get_settings(), ref, uv)
    except PinError as exc:
        typer.echo(f"error: {exc}", err=True)
        raise typer.Exit(1) from exc
    typer.echo(f"pinned {checkout.name} at {checkout}")
