"""Which chats share their pool's light sandbox (`fact.sdk.run_workspace.shares_sandbox`)."""

import pytest
from fact.core.types import RunInput, Task
from fact.sdk.run_workspace import shares_sandbox


@pytest.mark.parametrize(
    ("project", "subject", "pool", "dry", "shared"),
    [
        ("acme", None, "acme/default", False, True),  # planning
        ("_factory", "acme", "acme/default", False, True),  # AI edit, on the pool of the project it edits
        ("_factory", "acme", "_factory/docker", False, False),  # a setup: the factory's pool serves every project
        ("acme", None, "acme/default", True, False),
    ],
)
def test_a_chat_shares_a_sandbox_only_on_a_pool_of_the_project_it_works_on(
    project: str, subject: str | None, pool: str, *, dry: bool, shared: bool
) -> None:
    task = Task(key="fact:acme/plan-1", id="plan-1", title="t", body="")
    run = RunInput(run_id="r1", project=project, subject=subject, task=task, repos=[], runner_pool=pool, dry=dry)

    assert shares_sandbox(run) is shared
