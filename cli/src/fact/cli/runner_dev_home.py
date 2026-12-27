"""
What `fact runner join --dev` and `configure --dev` set: this checkout's `fact.local.yaml` and `.env` (`dev_home`).

Both files are git-ignored, and `fact dev`'s runner reads them as an installed one reads its runner home
(`docs/spec/connecting-a-runner.md`, Local dev runs the same split). Each write also reaches every pin's copy
(`fact.cli.use.copy_to_pins`), so the versions running from one take it too. `fact.yaml`, committed, is never written.
"""

from pathlib import Path
from typing import Any

import yaml
from fact.cli.dev_lock import LOCK_NAME, DevLock
from fact.cli.runner_home import Home, HomeError
from fact.cli.use import copy_to_pins
from fact.core.atomic_files import write_whole
from fact.core.runner_home import runner_home
from fact.core.runner_settings import RunnerSettings
from fact.core.settings import REPO_ROOT, AppEnv, Settings, config_file, overlay_file

SECTION = "runner"


class DevHome(Home):
    """The runner home `fact dev`'s runner has: this checkout's own files, its state in `data_dir`."""

    dev = True
    configure = "uv run fact runner configure --dev"

    def __init__(self, settings: Settings) -> None:
        super().__init__(config_file().parent)
        self._settings = settings
        self.config = overlay_file(AppEnv.LOCAL)
        self.data_dir = settings.data_dir
        self.logins = runner_home()  # where every runner of this account reads Codex's login
        self.api = settings.api_url
        self.named = f"Settings: {self.config}"
        self.not_connected = "What `fact dev` prints says what its runner is doing."

    def write(self, data: dict[str, Any]) -> None:
        """Write the `runner` section of `data`, once it validates; the rest of the file stays as written."""
        section = data.get(SECTION, {})
        RunnerSettings.model_validate(section)
        text = self.config.read_text(encoding="utf-8") if self.config.is_file() else ""
        write_whole(self.config, with_section(text, SECTION, section))
        copy_to_pins(self._settings, self.folder)

    def set_env(self, name: str, value: str | None, file: Path | None = None) -> None:
        super().set_env(name, value, file)
        copy_to_pins(self._settings, self.folder)


def dev_home(settings: Settings) -> DevHome:
    """Return the home of the `fact dev` running from this checkout; `HomeError` when none runs, or from another one."""
    if settings.env is not AppEnv.LOCAL:
        msg = f"FACT_ENV is {settings.env}: fact.local.yaml, which --dev writes, is read only when it is local"
        raise HomeError(msg)
    home = DevHome(settings)
    source = DevLock(settings.data_dir / LOCK_NAME).running_dev()
    if source is None:
        msg = "`fact dev` is not running, and --dev sets up its runner: start `uv run fact dev`, then run this again"
        raise HomeError(msg)
    if source.name and source.resolve() != REPO_ROOT.resolve():
        msg = f"`fact dev` runs from {source}: run this command there"
        raise HomeError(msg)
    return home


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
