"""`optimistic_queue`: which held tasks join Next up, in what order (Queue, `docs/spec/ui-tasks.md`)."""

from typing import Any

import pytest
from fact.api.optimistic_queue import optimistic_queue
from fact.core.scheduler import Hold, PlannedTask, ReadyTask


def _key(number: int) -> str:
    return f"gh:acme/app#{number}"


def _task(number: int, own: Hold | None = None, *on: int, project: Hold | None = None, **fields: Any) -> PlannedTask:  # noqa: ANN401
    """Return a task its `own` hold holds, waiting on the tasks `on`; `project` is what holds its whole project."""
    hold = project or own
    waiting_on = [_key(n) for n in on]
    task = ReadyTask(
        project="acme", task_key=_key(number), task_id=str(number), waiting_on=waiting_on, hold=hold, task_hold=own
    )
    return PlannedTask(task=task.model_copy(update=fields), hold=hold)


def _waits(number: int, *on: int, **fields: Any) -> PlannedTask:  # noqa: ANN401
    return _task(number, Hold.DEPENDENCY, *on, **fields)


@pytest.mark.parametrize(
    ("planned", "running", "joined"),
    [
        pytest.param(
            [_task(121), _task(122), _waits(123, 124), _waits(124, 122)],
            [],
            [(124, 3, [122]), (123, 4, [124])],
            id="a chain joins each task after the one it waits on, the numbering continuing",
        ),
        pytest.param(
            [
                _task(1),
                _waits(2, 1, effective_priority="low"),
                _waits(3, 1, effective_priority="high"),
                _waits(4, 2, 3),
            ],
            [],
            [(3, 2, [1]), (2, 3, [1]), (4, 4, [2, 3])],
            id="a diamond waits for both sides, which go by effective priority",
        ),
        pytest.param([_waits(2, 1)], [1], [(2, 1, [1])], id="a task waiting on a running one joins"),
        pytest.param([_task(1), _waits(2, 1, 99)], [], [], id="one waiting on a task outside the queue does not"),
        pytest.param(
            [_task(1), _task(3, Hold.NEEDS_HUMAN, 1), _waits(4, 3)],
            [],
            [],
            id="one held for a person does not, nor one behind it",
        ),
        pytest.param([_task(5, Hold.FAILURE_CAP)], [], [], id="one at the failure cap does not"),
        pytest.param([_task(1), _task(6, Hold.PARENT, 1)], [], [], id="one under a parent not ready does not"),
        pytest.param(
            [
                _task(1, project=Hold.PAUSED),
                _waits(2, 1, project=Hold.PAUSED),
                _task(3, Hold.NEEDS_HUMAN, project=Hold.PAUSED),
            ],
            [],
            [(1, 1, []), (2, 2, [1])],
            id="a paused project's tasks still form the queue",
        ),
    ],
)
def test_the_tasks_that_join_the_queue_and_their_places(
    planned: list[PlannedTask], running: list[int], joined: list[tuple[int, int, list[int]]]
) -> None:
    found = optimistic_queue(planned, [_key(n) for n in running])

    assert [(j.task.task_key, j.position, j.after) for j in found] == [
        (_key(number), position, tuple(_key(n) for n in after)) for number, position, after in joined
    ]
