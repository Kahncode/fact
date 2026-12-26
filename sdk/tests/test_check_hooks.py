"""`fact.sdk.check` on a project's hooks: `.fact/hooks/route.py` is required, follows the import rules and routes."""

from pathlib import Path

import pytest
from check_project import ROUTE, write_project
from fact.sdk import check


def _messages(fact_dir: Path) -> list[str]:
    return [str(p) for p in check.check(fact_dir)]


def test_a_fact_dir_without_route_fails(tmp_path: Path) -> None:
    fact_dir = write_project(tmp_path, route=None)

    assert _messages(fact_dir) == [
        ".fact/hooks/route.py: is missing: every project routes its tasks with a `@route` function there"
    ]


def test_two_route_functions_fail(tmp_path: Path) -> None:
    second = ROUTE.replace(
        "@route\n", "@route\ndef pick(task: TaskInfo) -> type[Workflow]:\n    return Workflow\n\n\n@route\n"
    )

    assert _messages(write_project(tmp_path, route=second)) == [
        ".fact/hooks/route.py: defines 2 `@route` functions; a hook is exactly one"
    ]


@pytest.mark.parametrize(
    ("line", "found"),
    [
        ("from fact.core.enums import StepExecutor", "imports fact.core.enums; a hook imports only fact.sdk of fact"),
        ("import temporalio", "imports temporalio; a hook imports only fact.sdk of fact"),
    ],
)
def test_a_hook_importing_more_of_fact_than_the_sdk_fails(tmp_path: Path, line: str, found: str) -> None:
    fact_dir = write_project(tmp_path, route=f"{line}\n{ROUTE}")

    assert f".fact/hooks/route.py: line 1: {found}" in _messages(fact_dir)


def test_a_route_raising_on_a_sample_task_fails_naming_the_task(tmp_path: Path) -> None:
    raising = ROUTE.replace(
        "    return next(", "    if task.complexity == 'complex':\n        raise ValueError('no')\n    return next("
    )

    messages = _messages(write_project(tmp_path, route=raising))

    assert messages == [  # the complex task of each work type
        f".fact/hooks/route.py: route raised ValueError: no (task gh:acme/app#{n})" for n in (3, 6, 9)
    ]


@pytest.mark.parametrize(
    "returned",
    ["'small'", "Workflow"],  # a name, not a class; a class that is no workflow of the version
)
def test_a_route_returning_no_workflow_of_the_version_fails(tmp_path: Path, returned: str) -> None:
    other = "from fact.sdk import TaskInfo, Workflow, route\n\n\n@route\ndef route(task: TaskInfo) -> type[Workflow]:\n"
    returns = f"    return {returned}  # ty: ignore[invalid-explicit-return]\n"  # what the sample tasks say, alone
    messages = _messages(write_project(tmp_path, route=other + returns))

    assert messages
    assert all("which is not a workflow of this version" in m for m in messages)


def test_a_hook_defined_outside_its_own_file_or_an_unknown_hook_file_fails(tmp_path: Path) -> None:
    fact_dir = write_project(tmp_path)
    (fact_dir / "hooks" / "triage.py").write_text(ROUTE.replace("def route(", "def triage("), encoding="utf-8")

    assert _messages(fact_dir) == [
        ".fact/hooks/triage.py: is no hook fact knows: one of ['route'], or `_`-prefixed for a helper",
        ".fact/hooks/triage.py: defines a `route` hook, which belongs in .fact/hooks/route.py",
    ]


def test_a_hook_may_import_a_helper_of_its_own(tmp_path: Path) -> None:
    fact_dir = write_project(tmp_path, route=ROUTE.replace("from ..workflows import small", "from ._pick import small"))
    (fact_dir / "hooks" / "_pick.py").write_text("from ..workflows import small\n", encoding="utf-8")

    assert _messages(fact_dir) == []
