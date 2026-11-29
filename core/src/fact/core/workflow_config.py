"""
Workflow config: `.fact/workflows/<name>.yaml`, the settings of workflow `<name>` beside its code.

`serves` says which tasks the workflow takes (`types` and `complexities`); `stages` gives each stage its harness,
model, prompt and fix limit, `*` the harness and model of every stage. `select_workflow` picks a task's workflow
among the files; a task none serves gets the project's `workflows.default`.
"""

import re
from pathlib import Path

from fact.core.project_config import FACT_DIR, ConfigError, load_config_file
from fact.core.types import ANY_STAGE, STAGE_NAME, Complexity, StageSettings, TaskType
from pydantic import BaseModel, ConfigDict, Field, field_validator

WORKFLOWS_DIR = "workflows"
WORKFLOW_SUFFIX = ".yaml"


def stage_settings_keys(v: dict[str, StageSettings]) -> dict[str, StageSettings]:
    """Check a workflow's stage keys: stage ids or `*`, which sets only `harness` and `model`."""
    for key, settings in v.items():
        if key == ANY_STAGE:
            if settings.prompt is not None or settings.max_fixes is not None:
                msg = f"stage {ANY_STAGE!r} sets only harness and model"
                raise ValueError(msg)
        elif not re.fullmatch(STAGE_NAME, key):
            msg = f"stage {key!r} must be a stage id (lowercase, digits, underscores) or {ANY_STAGE!r}"
            raise ValueError(msg)
    return v


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Serves(_Model):
    """The tasks a workflow takes: every list it sets must hold the task's value. Empty: chosen only as the default."""

    types: list[TaskType] = []
    complexities: list[Complexity] = []

    def specificity(self, task_type: str, complexity: str) -> int | None:
        """How closely it serves the task (type and complexity 3, type 2, complexity 1); None if it does not."""
        if not (self.types or self.complexities):
            return None
        if (self.types and task_type not in self.types) or (self.complexities and complexity not in self.complexities):
            return None
        return (2 if self.types else 0) + (1 if self.complexities else 0)


class WorkflowConfig(_Model):
    serves: Serves = Serves()
    stages: dict[str, StageSettings] = Field(default_factory=dict)  # by stage id; `*`: every stage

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


def select_workflow(configs: dict[str, WorkflowConfig], default: str, task_type: str, complexity: str) -> str:
    """
    Return the workflow a task runs: the one whose `serves` matches it most closely, else `default`.

    Type and complexity both named beats the type alone, which beats the complexity alone; a tie goes to the first
    name in alphabetical order.
    """
    ranked = sorted(
        ((-score, name) for name, c in configs.items() if (score := c.serves.specificity(task_type, complexity))),
    )
    return ranked[0][1] if ranked else default


def workflow_stages(configs: dict[str, WorkflowConfig], name: str) -> dict[str, StageSettings]:
    """Return the stage settings of workflow `name`; none for a workflow without a file."""
    config = configs.get(name)
    return dict(config.stages) if config is not None else {}


__all__ = [
    "WORKFLOWS_DIR",
    "WORKFLOW_SUFFIX",
    "ConfigError",
    "Serves",
    "WorkflowConfig",
    "load_workflow_configs",
    "select_workflow",
    "workflow_config_files",
    "workflow_stages",
]
