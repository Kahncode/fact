"""
Workflow config: `.fact/workflows/<name>.yaml`, the settings of workflow `<name>` beside its code.

`stages` gives each stage its prompt and fix limit. A step's harness and model are its code's (`fact.sdk.harness`),
never a setting here. Which workflow a task's run takes is the project's `route` hook's code (`fact.core.hooks`), never
a setting.
"""

import re
from pathlib import Path

from fact.core.config_files import ConfigError, load_config_file
from fact.core.project_config import FACT_DIR
from fact.core.types import STAGE_NAME, StageSettings
from pydantic import BaseModel, ConfigDict, Field, field_validator

WORKFLOWS_DIR = "workflows"
WORKFLOW_SUFFIX = ".yaml"


def stage_settings_keys(v: dict[str, StageSettings]) -> dict[str, StageSettings]:
    """Check a workflow's stage keys: stage ids."""
    for key in v:
        if not re.fullmatch(STAGE_NAME, key):
            msg = f"stage {key!r} must be a stage id (lowercase, digits, underscores)"
            raise ValueError(msg)
    return v


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class WorkflowConfig(_Model):
    stages: dict[str, StageSettings] = Field(default_factory=dict)  # by stage id

    @field_validator("stages")
    @classmethod
    def _stage_keys(cls, v: dict[str, StageSettings]) -> dict[str, StageSettings]:
        return stage_settings_keys(v)


def workflow_config_files(fact_dir: Path) -> list[Path]:
    """Return the workflow config files under `<fact_dir>/workflows/`, `_`-prefixed ones skipped, sorted."""
    folder = fact_dir / WORKFLOWS_DIR
    if not folder.is_dir():
        return []
    return sorted(p for p in folder.glob(f"*{WORKFLOW_SUFFIX}") if not p.name.startswith("_"))


def load_workflow_configs(home_path: Path) -> dict[str, WorkflowConfig]:
    """Load every `<home_path>/.fact/workflows/<name>.yaml`, by workflow name; a bad file raises `ConfigError`."""
    files = workflow_config_files(Path(home_path) / FACT_DIR)
    return {p.name.removesuffix(WORKFLOW_SUFFIX): load_config_file(p, WorkflowConfig) for p in files}


def workflow_stages(configs: dict[str, WorkflowConfig], name: str) -> dict[str, StageSettings]:
    """Return the stage settings of workflow `name`; none for a workflow without a file."""
    config = configs.get(name)
    return dict(config.stages) if config is not None else {}


__all__ = [
    "WORKFLOWS_DIR",
    "WORKFLOW_SUFFIX",
    "ConfigError",
    "WorkflowConfig",
    "load_workflow_configs",
    "workflow_config_files",
    "workflow_stages",
]
