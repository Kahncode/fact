"""`CheckpointSteps.limit_to` and `unlimit`: a read-only limit set inside another (a `converse` in a limited step)."""

from typing import Any, cast

from fact.core.activity_contract import BRANCH_HEADS, WORKTREE_STATES
from fact.core.types import WorkspaceHandle
from fact.sdk.checkpoints import CheckpointSteps

HANDLE = WorkspaceHandle(run_id="run-1", root="/w", task_queue="runner-local-1", repos={"acme/widget": "/w/widget"})


class _Run:
    """The run's workspace and activities, as `limit_to` reads them: each read returns a new value."""

    def __init__(self) -> None:
        self.reads = 0

    async def workspace(self) -> WorkspaceHandle:
        return HANDLE

    async def activity(self, name: str, _spec: object, _type: type) -> dict[str, str]:
        self.reads += 1
        return {"acme/widget": {BRANCH_HEADS: "head", WORKTREE_STATES: "tree"}[name] + str(self.reads)}


async def test_a_read_only_limit_inside_a_path_limit_gives_it_back() -> None:
    checkpoints = CheckpointSteps(cast("Any", _Run()))
    await checkpoints.limit_to(("docs/**",))
    await checkpoints.limit_to((), read_only=True)  # an `answer` session for the limited step's question
    inner = checkpoints.limit
    assert inner is not None
    assert (inner.read_only, inner.since, inner.trees) == (True, {"acme/widget": "head2"}, {"acme/widget": "tree3"})
    checkpoints._note_outside({"acme/widget": ["README.md"]})  # noqa: SLF001 - what its checkpoint refused

    assert checkpoints.unlimit() == {"acme/widget": ["README.md"]}
    outer = checkpoints.limit
    assert outer is not None
    assert (outer.paths, outer.read_only, outer.since, outer.trees) == (
        ("docs/**",),
        False,
        {"acme/widget": "head1"},
        {},
    )
    assert checkpoints.unlimit() == {}
    assert checkpoints.limit is None
