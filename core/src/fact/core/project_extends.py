"""
A project's base (`extends` in `.fact/project.yaml`): the `.fact/` tree its own is laid over.

`extends: stock` is fact's own `.fact/` at the factory SHA serving the project; `extends: {repo, ref, path}` any
repository at any ref, never interpreted. The two forms are told apart by their shape: `stock` is only ever the bare
word, never a ref. A base gives `BASE_FOLDERS`; a project file at a base file's path replaces it whole, and the rest
(`project.yaml`, `repo.yaml`, `schedules/`, `sandboxes/`) is always the project's (`fact.sdk.extends` combines them).
A base that itself names a base is refused: one level (`docs/spec/06-workflow-authoring.md`, Shared workflows).
"""

from pathlib import Path, PurePosixPath
from typing import Literal

import yaml
from fact.core.config_files import load_config_file
from pydantic import BaseModel, ConfigDict, Field, field_validator

FACT_DIR = ".fact"
PROJECT_FILE = "project.yaml"
STOCK = "stock"  # `extends: stock`: fact's own `.fact/` at the factory SHA serving the project
BASE_FOLDERS = ("workflows", "scorers", "hooks", "prompts", "templates")  # what a base gives the project extending it
REPOSITORY = r"^[A-Za-z0-9-]+/[A-Za-z0-9._-]+$"  # GitHub's `owner/name`


class ExtendsConfig(BaseModel):
    """
    A base in any repository at any ref (`extends: {repo, ref, path}`): its `.fact/` the project's is laid over.

    `ref` is a branch, a tag or a SHA, never interpreted: the worker resolves it with `git ls-remote` in its config
    round. `path` is the base's folder in that repository, `.fact` by default.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    repo: str = Field(pattern=REPOSITORY)  # `owner/name`
    ref: str = Field(min_length=1, max_length=255, pattern=r"^[^\s~^:?*\[\\-][^\s~^:?*\[\\]*$")  # never an option
    path: str = FACT_DIR

    @field_validator("path")
    @classmethod
    def _relative(cls, value: str) -> str:
        """Refuse a path outside the repository: absolute, with `..`, or empty."""
        parts = PurePosixPath(value).parts
        if not parts or PurePosixPath(value).is_absolute() or ".." in parts or "\\" in value:
            msg = f"path {value!r} must be a folder of the base's repository, such as `.fact`"
            raise ValueError(msg)
        return PurePosixPath(value).as_posix()


type Extends = Literal["stock"] | ExtendsConfig


class _ExtendsOnly(BaseModel):
    """The `extends` of a `.fact/project.yaml`, every other key ignored (`read_extends`)."""

    model_config = ConfigDict(extra="ignore", frozen=True)

    extends: Extends | None = None


def read_extends(fact_dir: Path) -> Extends | None:
    """
    Return the base `<fact_dir>/project.yaml` extends, None without one (or without the file); `ConfigError` if invalid.

    Read alone, before the base is laid under the folder: the rest of the file is checked on the combined tree.
    """
    path = Path(fact_dir) / PROJECT_FILE
    if not path.is_file():
        return None
    return load_config_file(path, _ExtendsOnly).extends


def names_a_base(fact_dir: Path) -> bool:
    """Whether `<fact_dir>/project.yaml` has an `extends` key, whatever its value: a base that does is refused."""
    path = Path(fact_dir) / PROJECT_FILE
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8")) if path.is_file() else None
    except OSError, UnicodeDecodeError, yaml.YAMLError:
        return False  # unreadable: not a base's own `extends`, and the base gives no `project.yaml` anyway
    return isinstance(raw, dict) and "extends" in raw
