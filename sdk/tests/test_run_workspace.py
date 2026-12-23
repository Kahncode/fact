"""Which chats share their pool's light sandbox (`fact.sdk.run_workspace.shares_sandbox`)."""

import pytest
from fact.core.types import RunInput, Task
from fact.sdk.run_workspace import shares_sandbox


@pytest.mark.parametrize(
    ("pool", "dry", "shared"),
    [
        ("acme/default", False, True),
        ("_factory/docker", False, False),  # no project's pool
        ("acme/default", True, False),
    ],
)
def test_a_chat_shares_a_sandbox_only_on_a_pool_of_the_project_it_works_on(
    pool: str, *, dry: bool, shared: bool
) -> None:
    task = Task(key="fact:acme/plan-1", id="plan-1", title="t", body="")
    run = RunInput(run_id="r1", project="acme", task=task, repos=[], runner_pool=pool, dry=dry)

    assert shares_sandbox(run) is shared
