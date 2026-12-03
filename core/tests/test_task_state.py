"""`open_state`: the one rule that decides a task's state, an idea included."""

import pytest
from fact.core.tasks.views import TaskState, open_state

OPEN = {"closed": False, "needs_human": False, "running": False, "ready": True, "blocked_by": ()}


@pytest.mark.parametrize(
    ("fields", "state"),
    [
        ({"idea": True}, TaskState.idea),  # an idea, even one carrying `fact:ready`
        ({"idea": True, "ready": False}, TaskState.idea),
        ({"idea": True, "running": True}, TaskState.running),
        ({"idea": True, "needs_human": True}, TaskState.needs_human),
        ({"idea": True, "closed": True}, TaskState.closed),
        ({"ready": False}, TaskState.planned),
        ({"blocked_by": ("gh:acme/app#1",)}, TaskState.blocked),
        ({}, TaskState.ready),
    ],
)
def test_an_idea_comes_after_closed_held_and_running(fields: dict[str, object], state: TaskState) -> None:
    assert open_state(**(OPEN | fields)) == state  # type: ignore[arg-type]
