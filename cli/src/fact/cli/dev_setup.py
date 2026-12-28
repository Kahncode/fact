"""
What `fact dev` asks before it starts anything (`docs/spec/connecting-a-runner.md`, `fact dev` sets itself up).

At a terminal it asks only about what is missing, or with `--configure` about what is set too: the Temporal CLI (the
`PATH`'s, else the pinned one of `~/.fact/tools`, `fact.core.temporal_cli`, which it offers to install), pnpm, and the
GitHub App, saved to this checkout's `.env` and every pin's copy (`fact.core.dev_home_files`) once its key loads. The
App may be left for later: `<data_dir>/github-app-later` keeps that answer, and each start then says it in one line.
Without a terminal nothing is asked: a missing tool stops `fact dev`, naming its fix.
"""

import os
import shutil
from collections.abc import Callable, Mapping
from pathlib import Path

import typer
from fact.cli import prompts as terminal
from fact.cli.prompts import Option, Prompts, TerminalPrompts
from fact.cli.use import PNPM_MISSING
from fact.core import temporal_cli
from fact.core.dev_home_files import DevHome
from fact.core.github.app import GitHubApp
from fact.core.github.app_models import GitHubAppConfigError
from fact.core.release_download import ReleaseDownloadError, tools_dir
from fact.core.settings import Settings, config_file

PROMPTS: Callable[[], Prompts] = TerminalPrompts  # tests put a stand-in here
TEMPORAL_MISSING = (
    "`temporal` is not on PATH, nor the pinned one in ~/.fact/tools: run "
    "`uv run --no-project python -I scripts/install_tools.py temporal-cli`"
)
LATER_FILE = "github-app-later"  # in `data_dir`: the person left the App for later
APP_ID_VAR, APP_KEY_VAR = "FACT_GITHUB_APP_ID", "FACT_GITHUB_APP_PRIVATE_KEY_PATH"
NOT_SET = "no GitHub App is set"


def find_temporal() -> str | None:
    """Return the Temporal CLI of this machine: the `PATH`'s, else the pinned one in `~/.fact/tools`."""
    if (on_path := shutil.which("temporal")) is not None:
        return on_path
    pinned = temporal_cli.installed_path(tools_dir())
    return str(pinned) if pinned.is_file() else None


def with_temporal(env: Mapping[str, str], temporal_exe: str) -> dict[str, str]:
    """Return `env` with `temporal_exe` on its `PATH`: the `fact dev` of a pin may pin another version, not installed."""
    folders, folder = [p for p in env.get("PATH", "").split(os.pathsep) if p], str(Path(temporal_exe).parent)
    return dict(env) if folder in folders else {**env, "PATH": os.pathsep.join([*folders, folder])}


def set_up(settings: Settings, *, configure: bool) -> str:
    """Ask for what is missing here (`configure`: for what is set too) and return the Temporal CLI to start."""
    asking = PROMPTS() if terminal.interactive() else None
    try:
        temporal_exe = _temporal(asking)
        if asking is not None:
            _pnpm(asking)
        _github_app(settings, asking, configure=configure)
    except KeyboardInterrupt:
        typer.echo("\nStopped: nothing is started.", err=True)
        raise typer.Exit(1) from None
    return temporal_exe


def _stop(message: str) -> typer.Exit:
    typer.echo(f"error: {message}", err=True)
    return typer.Exit(1)


def _temporal(prompts: Prompts | None) -> str:
    if (found := find_temporal()) is not None:
        return found
    if prompts is None or not prompts.confirm(
        f"fact dev needs the Temporal CLI, which is not on this machine. Install {temporal_cli.VERSION} in {tools_dir()}?"
    ):
        raise _stop(TEMPORAL_MISSING)
    try:
        path = temporal_cli.install(tools_dir())
    except (ReleaseDownloadError, OSError, KeyError) as exc:  # `KeyError`: no release for this machine
        msg = f"the Temporal CLI did not install ({exc}): install it from https://docs.temporal.io/cli#install"
        raise _stop(msg) from exc
    prompts.say(f"Installed the Temporal CLI: {path}")
    return str(path)


def _pnpm(prompts: Prompts) -> None:
    """Wait for pnpm, which the UI's dev server needs; without a terminal that server says it is missing."""
    options = [Option(value=True, name="Check again"), Option(value=False, name="Stop")]
    while shutil.which("pnpm") is None:
        if not prompts.select(f"{PNPM_MISSING}. Then:", options, default=True):
            raise typer.Exit(1)


def _github_app(settings: Settings, prompts: Prompts | None, *, configure: bool) -> None:
    problem = app_problem(settings)
    later = settings.data_dir / LATER_FILE
    ask = prompts is not None and (configure or (problem and not later.exists()))
    if ask and _ask_app(settings, prompts):
        later.unlink(missing_ok=True)
        return
    if ask and problem:
        later.touch()
    if problem:
        typer.echo(f"No GitHub: {problem}. `uv run fact dev --configure` sets the GitHub App.")


def app_problem(settings: Settings) -> str:
    """Why fact cannot sign in as its GitHub App ("" when its key loads), without calling GitHub."""
    path = settings.github_app_private_key_path
    if not settings.github_app_id or (settings.github_app_private_key is None and path in (None, Path())):
        return NOT_SET
    try:
        GitHubApp.from_settings(settings).app_jwt()
    except (GitHubAppConfigError, UnicodeDecodeError) as exc:
        return str(exc) if isinstance(exc, GitHubAppConfigError) else f"{path} is not a PEM file"
    return ""


def _ask_app(settings: Settings, prompts: Prompts) -> bool:
    """Ask for the App's ID and key and save them once the key loads; return False when it is left as it is."""
    if settings.github_app_private_key is not None:
        prompts.say("The GitHub App's key is FACT_GITHUB_APP_PRIVATE_KEY's, which wins over a file: change it there.")
        return False
    prompts.say(
        "fact reaches GitHub as a GitHub App of yours: docs/guides/development.md, GitHub App for development, "
        "says how to create one. Leave an answer empty to set it up later."
    )
    app_id = prompts.text("The App's ID:", settings.github_app_id or "", lambda _text: "")
    if not app_id:
        return False

    def problem(typed: str) -> str:
        if not typed:
            return ""
        return app_problem(
            settings.model_copy(update={"github_app_id": app_id, "github_app_private_key_path": _absolute(typed)})
        )

    path = settings.github_app_private_key_path
    # a relative one is from this folder, and would be from a pin's own in its copy: it is saved whole
    current = "" if path is None or path == Path() else str(config_file().parent.resolve() / path.expanduser())
    typed = prompts.text("The file of its private key (.pem):", current, problem)
    if not typed:
        return False
    home = DevHome(settings)
    home.set_env(APP_ID_VAR, dotenv_value(app_id))
    home.set_env(APP_KEY_VAR, dotenv_value(str(_absolute(typed))))
    prompts.say(f"Saved the GitHub App in {home.dotenv}.")
    return True


def _absolute(typed: str) -> Path:
    """Return the path typed, from the folder the person is in."""
    return Path(typed.strip("\"'")).expanduser().absolute()


def dotenv_value(text: str) -> str:
    """Return `text` as a `.env` value: as it is, or in single quotes when a character of it would be read otherwise."""
    if not any(c in text for c in " #'\"\t"):
        return text
    escaped = text.replace("\\", "\\\\").replace("'", "\\'")
    return f"'{escaped}'"
