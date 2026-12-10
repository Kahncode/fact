"""
The optional `tare.yaml` at the root of the measured repository: it only overrides detection.

    exclude: [vendor/, "**/fixtures/**"]   # left out of every count (gitignore syntax)
    generated: [api/openapi.json]          # counted as generated, beside what tare detects
    tests: [testing/]                      # counted as tests, beside what tare detects
    modules:                               # regrouped modules: a name and the paths it takes
      web: [web/, site/]
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

CONFIG_FILE = "tare.yaml"
LIST_KEYS = ("exclude", "generated", "tests")


class ConfigError(ValueError):
    pass


@dataclass(frozen=True)
class Config:
    exclude: tuple[str, ...] = ()
    generated: tuple[str, ...] = ()
    tests: tuple[str, ...] = ()
    modules: dict[str, tuple[str, ...]] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return {
            "exclude": list(self.exclude),
            "generated": list(self.generated),
            "tests": list(self.tests),
            "modules": {name: list(paths) for name, paths in self.modules.items()},
        }


def _patterns(raw: Any, where: str) -> tuple[str, ...]:  # noqa: ANN401 (YAML data)
    if raw is None:
        return ()
    if not isinstance(raw, list) or not all(isinstance(item, str) and item for item in raw):
        msg = f"{CONFIG_FILE}: {where} must be a list of path patterns"
        raise ConfigError(msg)
    return tuple(raw)


def parse(raw: Any) -> Config:  # noqa: ANN401 (YAML data)
    if raw is None:
        return Config()
    if not isinstance(raw, dict):
        msg = f"{CONFIG_FILE} must be a mapping"
        raise ConfigError(msg)
    unknown = sorted(set(raw) - {*LIST_KEYS, "modules"})
    if unknown:
        msg = (
            f"{CONFIG_FILE}: unknown keys {', '.join(map(str, unknown))} (known: {', '.join((*LIST_KEYS, 'modules'))})"
        )
        raise ConfigError(msg)
    modules = raw.get("modules") or {}
    if not isinstance(modules, dict):
        msg = f"{CONFIG_FILE}: modules must map a module name to a list of path patterns"
        raise ConfigError(msg)
    return Config(
        **{key: _patterns(raw.get(key), key) for key in LIST_KEYS},
        modules={str(name): _patterns(paths, f"modules.{name}") for name, paths in modules.items()},
    )


def load(path: Path) -> Config:
    """Read a `tare.yaml`; a missing file is the empty config."""
    if not path.is_file():
        return Config()
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as error:
        msg = f"{path}: {error}"
        raise ConfigError(msg) from error
    return parse(raw)
