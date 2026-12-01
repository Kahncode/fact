"""The internal task source: a run end holds an internal task on its row as it holds an issue."""

import pytest
from fact.core.activity_contract import ReportStatusInput, TaskEvent
from fact.core.holds import NEEDS_HUMAN
from fact.core.tasks import InternalTask, InternalTaskSource
from fact.core.tasks.events import report
from fact.core.tasks.views import TaskState
from fact.core.types import Task

KEY = "fact:acme/nightly"


class Rows:
    """`InternalTasks` over one row's labels."""

    def __init__(self, labels: list[str] | None, *, closed: bool = False) -> None:
        self.labels = labels  # None: no row
        self.closed = closed

    async def read(self, key: str) -> InternalTask | None:
        if self.labels is None:
            return None
        return InternalTask(
            task=Task(key=key, id="nightly", title="Nightly"), labels=tuple(self.labels), closed=self.closed
        )

    async def set_labels(self, key: str, add: list[str], remove: list[str]) -> None:
        del key
        assert self.labels is not None
        self.labels = [n for n in self.labels if n not in remove] + [n for n in add if n not in self.labels]


async def _end(event: TaskEvent, labels: list[str]) -> tuple[Rows, InternalTaskSource]:
    rows = Rows(labels)
    source = InternalTaskSource(rows)
    await report(source, ReportStatusInput(run_id="r1", project="acme", task_key=KEY, event=event))
    return rows, source


@pytest.mark.parametrize("event", ["needs_human", "stopped", "nothing_to_do", "pr_opened", "closed"])
async def test_a_holding_end_adds_the_label_to_the_row(event: TaskEvent) -> None:
    rows, _ = await _end(event, [])
    assert rows.labels == [NEEDS_HUMAN]


async def test_a_run_start_writes_no_running_label() -> None:
    rows, _ = await _end("run_started", [])
    assert rows.labels == []


async def test_a_task_without_a_row_is_closed() -> None:
    assert await InternalTaskSource(Rows(None)).is_closed(KEY)


async def test_a_closed_created_task_is_viewed_closed() -> None:
    view = await InternalTaskSource(Rows([], closed=True)).view(KEY)
    assert view is not None
    assert view.state == TaskState.closed
