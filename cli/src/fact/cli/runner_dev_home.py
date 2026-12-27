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
from fact.core.settings_sections import UsageReserve

SECTION = "runner"
ACCOUNTS = ("claude", "codex")  # the sections whose usage reserve `configure` sets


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
        """
        Write the `runner` section of `data`, once it validates, and the usage reserves it changes.

        The rest of the file stays as written, the other keys and the comments of a reserve's section included.
        """
        section = data.get(SECTION, {})
        RunnerSettings.model_validate(section)
        text = self.config.read_text(encoding="utf-8") if self.config.is_file() else ""
        text = with_section(text, SECTION, section)
        before = self.read()
        for account in ACCOUNTS:
            held = _reserve_in(before, account)
            for window, share in _reserve_in(data, account).items():
                if held.get(window) != share:
                    text = with_value(text, (account, "reserve", window), share)
        write_whole(self.config, text)
        copy_to_pins(self._settings, self.folder)

    def reserve(self, section: str) -> UsageReserve:
        """Return the reserve `fact dev`'s runner has now, `fact.yaml`'s where `fact.local.yaml` sets none."""
        return getattr(type(self._settings)(), section).reserve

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


def _reserve_in(data: dict[str, Any], account: str) -> dict[str, float]:
    return (data.get(account) or {}).get("reserve") or {}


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


def with_value(text: str, path: tuple[str, ...], value: object) -> str:
    """Return the YAML mapping `text` with the one value at `path` set, every other line and comment as written."""
    node = yaml.compose(text, Loader=yaml.SafeLoader)
    for depth, key in enumerate(path):
        if not isinstance(node, yaml.MappingNode) or node.flow_style:  # `{...}`, or nothing after its key
            return _replaced(text, node, _nested(path[depth:], value)) if node else _appended(text, path, value)
        child = next((held for name, held in node.value if name.value == key), None)
        if child is None and depth == 0:
            return _appended(text, path, value)
        if child is None:
            last: yaml.Node = node
            while isinstance(last, yaml.MappingNode) and not last.flow_style:
                last = last.value[-1][1]
            end = text.find("\n", last.end_mark.index)
            end = len(text) if end < 0 else end
            indent = " " * node.value[0][0].start_mark.column
            return f"{text[:end]}\n{indent}{_inline(_nested(path[depth:], value))[1:-1]}{text[end:]}"
        node = child
    return _replaced(text, node, value)


def _appended(text: str, path: tuple[str, ...], value: object) -> str:
    return with_section(text, path[0], _nested(path[1:], value))


def _nested(path: tuple[str, ...], value: object) -> Any:  # noqa: ANN401 - a mapping per key of `path`, then `value`
    return {path[0]: _nested(path[1:], value)} if path else value


def _merged(held: object, given: object) -> object:
    if not isinstance(held, dict) or not isinstance(given, dict):
        return given
    return {**held, **{key: _merged(held.get(key), value) for key, value in given.items()}}


def _replaced(text: str, node: yaml.Node, value: object) -> str:
    """Return `text` with `value` in the place of `node`, merged in the mapping it is written as on one line."""
    start, end = node.start_mark.index, node.end_mark.index
    written = _inline(_merged(yaml.safe_load(text[start:end]), value))
    return f"{text[:start]}{written if end > start else f' {written}'}{text[end:]}"


def _inline(value: object) -> str:
    line = yaml.safe_dump([value], default_flow_style=True, sort_keys=False, allow_unicode=True, width=float("inf"))
    return line.strip()[1:-1]
