"""The bodies of the benchmark routes (`fact.api.routers.benchmarks`)."""

from datetime import datetime
from typing import Self

from fact.api.benchmark_points import PointOut
from fact.api.benchmark_progress import TaskProgress
from fact.api.comparison_schemas import ComparisonUse
from fact.core.benchmarks import BenchmarkTask
from fact.core.task_mirror_models import MirroredTask
from fact.core.types import Complexity, TaskType
from pydantic import BaseModel, Field, model_validator

TITLE_MAX_CHARS = 300
BODY_MAX_CHARS = 65536  # GitHub's own limit on an issue body
MAX_LABELS = 50
MAX_REPOSITORIES = 50


class BenchmarkAdd(BaseModel):
    """
    A new benchmark task: a copy of `task_key`, or written by hand (`title`, `body` and the rest).

    A copy takes the task's text, labels and base SHAs; `base_sha` given overrides the base of the repositories it
    names. Written by hand, `base_sha` names every repository of the project.
    """

    task_key: str | None = Field(default=None, min_length=1, max_length=300)
    title: str | None = Field(default=None, min_length=1, max_length=TITLE_MAX_CHARS)
    body: str = Field(default="", max_length=BODY_MAX_CHARS)
    work_type: TaskType = "feature"
    complexity: Complexity = "standard"
    labels: list[str] = Field(default_factory=list, max_length=MAX_LABELS)
    base_sha: dict[str, str] = Field(default_factory=dict, max_length=MAX_REPOSITORIES)  # full name -> commit

    @model_validator(mode="after")
    def _copy_or_written(self) -> Self:
        if (self.task_key is None) == (self.title is None):
            msg = "name either task_key (a copy) or title (written by hand)"
            raise ValueError(msg)
        return self


class BenchmarkTaskRow(BaseModel):
    """A benchmark task in the list: what it is, where it stands and its newest points."""

    key: str
    title: str
    work_type: str | None = None
    complexity: str | None = None
    copied_from: str | None = None  # the original's key, for reference: fact never reads it again
    created_at: datetime
    progress: TaskProgress = Field(default_factory=TaskProgress)
    recent: list[PointOut] = Field(default_factory=list)  # its newest points, oldest first
    comparisons: list[ComparisonUse] = Field(default_factory=list)  # those going now that use it

    @classmethod
    def row_of(
        cls,
        bench: BenchmarkTask,
        row: MirroredTask,
        progress: TaskProgress,
        recent: list[PointOut],
        comparisons: list[ComparisonUse],
    ) -> BenchmarkTaskRow:
        return cls(
            key=bench.task_key,
            title=row.title,
            work_type=row.work_type,
            complexity=row.complexity,
            copied_from=bench.copied_from,
            created_at=bench.created_at,
            progress=progress,
            recent=recent,
            comparisons=comparisons,
        )


class BenchmarkTaskOut(BaseModel):
    """A benchmark task: its copied text and routing fields, where each repository starts, and where it stands."""

    key: str
    title: str
    body: str
    work_type: str | None = None
    complexity: str | None = None
    labels: list[str] = Field(default_factory=list)
    base_sha: dict[str, str] = Field(default_factory=dict)
    copied_from: str | None = None  # the original's key, for reference: fact never reads it again
    created_at: datetime
    progress: TaskProgress = Field(default_factory=TaskProgress)
    comparisons: list[ComparisonUse] = Field(default_factory=list)  # those going now that use it

    @classmethod
    def of(
        cls,
        bench: BenchmarkTask,
        row: MirroredTask,
        progress: TaskProgress | None = None,
        comparisons: list[ComparisonUse] | None = None,
    ) -> BenchmarkTaskOut:
        return cls(
            key=bench.task_key,
            title=row.title,
            body=row.body or "",
            work_type=row.work_type,
            complexity=row.complexity,
            labels=list(row.labels or []),
            base_sha=dict(bench.base_sha),
            copied_from=bench.copied_from,
            created_at=bench.created_at,
            progress=progress or TaskProgress(),
            comparisons=comparisons or [],
        )


class BenchmarkRunAsk(BaseModel):
    """Run: fill the current key's point of one benchmark task (`task_key`), or of every one (None)."""

    task_key: str | None = Field(default=None, min_length=1, max_length=300)


class FillOut(BaseModel):
    """The project's open fill after a trigger: the points it runs, and what asked for it."""

    id: int
    points: list[int]
    triggers: list[str]
    started_at: datetime
