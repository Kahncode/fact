"""
Schedule config: `.fact/schedules/<name>.yaml`, one scheduled task of the project per file (`12-integrations.md`).

A scheduled task is an internal task: `cron` (5 fields, always UTC) says when it fires, `workflow` which workflow runs it
(named: it never routes), and its body is a prompt file of `.fact/prompts/` or `body` inline. `<name>`, the
file's stem, is its key.
"""

from datetime import UTC, datetime
from pathlib import Path
from typing import Self

from croniter import croniter
from fact.core.config_files import ConfigError, load_config_file
from fact.core.project_config import FACT_DIR
from fact.core.types import PROMPT_NAME, Complexity, Priority, TaskType
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

SCHEDULES_DIR = "schedules"
SCHEDULE_SUFFIX = ".yaml"
CRON_FIELDS = 5  # minute, hour, day of month, month, day of week
# each scheduled task's Temporal Schedule, `fact-schedule-<project>-<name>`: the API keeps them in step with the files
TEMPORAL_SCHEDULE_PREFIX = "fact-schedule-"


def temporal_schedule_id(project: str, name: str) -> str:
    """Return the id of the Temporal Schedule that fires the project's scheduled task `name`."""
    return f"{TEMPORAL_SCHEDULE_PREFIX}{project}-{name}"


def cron_error(cron: str) -> str:
    """Why `cron` is not a 5-field cron expression; "" when it is one."""
    if len(cron.split()) != CRON_FIELDS:
        return f"cron {cron!r} must have {CRON_FIELDS} fields (minute hour day-of-month month day-of-week), in UTC"
    if not croniter.is_valid(cron):
        return f"cron {cron!r} is not a valid cron expression"
    return ""


class ScheduleConfig(BaseModel):
    """One scheduled task: when it fires (UTC), the workflow it runs, its body and the task fields of its runs."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    title: str = Field(min_length=1)
    cron: str  # 5 fields, always UTC: there is no timezone field
    workflow: str = Field(min_length=1)  # a workflow of the project, by name
    prompt: str | None = Field(default=None, pattern=PROMPT_NAME)  # `.fact/prompts/<prompt>.md`, the task body
    body: str | None = None  # the task body inline
    priority: Priority = "low"  # maintenance yields to tracker work in the pool
    type: TaskType = "chore"
    complexity: Complexity = "standard"
    enabled: bool = True  # false is the off switch

    @field_validator("cron")
    @classmethod
    def _valid_cron(cls, value: str) -> str:
        if error := cron_error(value):
            raise ValueError(error)
        return value

    @model_validator(mode="after")
    def _one_body(self) -> Self:
        if (self.prompt is None) == (self.body is None):
            msg = "set exactly one of prompt (a file in .fact/prompts/) or body"
            raise ValueError(msg)
        return self

    def next_fire(self, after: datetime) -> datetime:
        """Return the first time strictly after `after` the schedule fires, in UTC."""
        return next_fire(self.cron, after)


def next_fire(cron: str, after: datetime) -> datetime:
    """Return the first time strictly after `after` (timezone-aware) that `cron`, read in UTC, fires; in UTC."""
    if after.tzinfo is None:
        msg = "after must be timezone-aware"
        raise ValueError(msg)
    return croniter(cron, after.astimezone(UTC)).get_next(datetime).astimezone(UTC)


def schedule_files(fact_dir: Path) -> list[Path]:
    """Return the schedule files under `<fact_dir>/schedules/`, sorted."""
    folder = fact_dir / SCHEDULES_DIR
    if not folder.is_dir():
        return []
    return sorted(folder.glob(f"*{SCHEDULE_SUFFIX}"))


def load_schedules(home_path: Path) -> dict[str, ScheduleConfig]:
    """Load every `<home_path>/.fact/schedules/<name>.yaml`, by name (the file's stem); a bad file raises `ConfigError`."""
    files = schedule_files(Path(home_path) / FACT_DIR)
    return {p.name.removesuffix(SCHEDULE_SUFFIX): load_config_file(p, ScheduleConfig) for p in files}


__all__ = [
    "SCHEDULES_DIR",
    "SCHEDULE_SUFFIX",
    "ConfigError",
    "ScheduleConfig",
    "cron_error",
    "load_schedules",
    "next_fire",
    "schedule_files",
]
