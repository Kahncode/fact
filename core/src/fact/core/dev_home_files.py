"""
The runner home of `fact dev`'s runner: its checkout's `fact.local.yaml` and `.env`, and every pin's copies of them.

Both files are git-ignored, and `fact dev`'s runner reads them as an installed one reads its runner home
(`docs/spec/connecting-a-runner.md`, Local dev runs the same split). Each write also reaches every pin's copy
(`copy_to_pins`), so the versions running from one take it too. `fact.yaml`, committed, is never written. A runner that
runs from a pin is told the checkout whose files it changes by `DEV_CHECKOUT_VAR` (`fact.cli.dev_runner`).
"""

import os
from pathlib import Path
from typing import Any

import yaml
from fact.core.atomic_files import write_whole
from fact.core.pins import FACTORY_SUBDIR
from fact.core.runner_home import runner_home
from fact.core.runner_home_files import DOTENV, Home
from fact.core.runner_settings import RunnerSettings
from fact.core.settings import AppEnv, Settings, config_file, overlay_file, reads_runner_home

DEV_CHECKOUT_VAR = "FACT_DEV_CHECKOUT"  # the checkout `fact dev` was started in, given to its runner
LOCAL_CONFIG = "fact.local.yaml"  # this machine's own settings
SECTION = "runner"


class DevHome(Home):
    """The runner home `fact dev`'s runner has: this checkout's own files, its state in `data_dir`."""

    dev = True
    configure = "uv run fact runner configure --dev"

    def __init__(self, settings: Settings, checkout: Path | None = None) -> None:
        """`checkout`: whose files they are; the one this process runs from by default."""
        super().__init__(checkout or config_file().parent)
        self._settings = settings
        self.config = self.folder / LOCAL_CONFIG if checkout else overlay_file(AppEnv.LOCAL)
        self.data_dir = settings.data_dir
        self.logins = runner_home()  # where every runner of this account reads Codex's login
        self.api = settings.api_url
        self.named = f"Settings: {self.config}"
        self.not_connected = "What `fact dev` prints says what its runner is doing."

    def write(self, data: dict[str, Any]) -> None:
        """Write the `runner` section of `data`, once it validates; the rest of the file stays as written."""
        section = data.get(SECTION, {})
        RunnerSettings.model_validate(section)
        with self.editing():
            text = self.config.read_text(encoding="utf-8") if self.config.is_file() else ""
            write_whole(self.config, with_section(text, SECTION, section))
            copy_to_pins(self._settings, self.folder)

    def set_env(self, name: str, value: str | None, file: Path | None = None) -> None:
        with self.editing():
            super().set_env(name, value, file)
            copy_to_pins(self._settings, self.folder)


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


def with_section(text: str, key: str, value: object) -> str:
    """Return the YAML mapping `text` with its top-level `key` set to `value`, the lines of the others as written."""
    section = yaml.safe_dump({key: value}, sort_keys=False, allow_unicode=True)
    root = yaml.compose(text, Loader=yaml.SafeLoader)
    if root is None:  # empty, or comments alone
        return f"{text.rstrip()}\n{section}".lstrip()
    if not isinstance(root, yaml.MappingNode) or root.flow_style:
        return yaml.safe_dump({**yaml.safe_load(text), key: value}, sort_keys=False, allow_unicode=True)
    lines = text.splitlines(keepends=True)
    starts = [(name.value, name.start_mark.line) for name, _ in root.value]
    at = next((n for n, (name, _) in enumerate(starts) if name == key), None)
    if at is None:
        return f"{text.rstrip()}\n{section}"
    start, end = starts[at][1], starts[at + 1][1] if at + 1 < len(starts) else len(lines)
    while end > start + 1 and (not lines[end - 1].strip() or lines[end - 1].startswith("#")):
        end -= 1  # what stands before the next key is that key's
    return "".join([*lines[:start], section, *lines[end:]])


def home_of(settings: Settings) -> Home:
    """Return the home whose files a running runner's pools come from: its runner home, else its checkout's own files."""
    if reads_runner_home():
        return Home(config_file().parent)
    checkout = os.environ.get(DEV_CHECKOUT_VAR)
    return DevHome(settings, Path(checkout) if checkout else None)
