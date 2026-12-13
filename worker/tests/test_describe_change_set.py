"""`describe_change_set`: the project's `.fact/templates/pr_body.md` replaces the default body; the footer stays."""

from pathlib import Path

import pytest
from fact.core.change_set_inputs import DescribeChangeSetInput
from fact.core.types import RepoCheckout, Task, WorkspaceHandle
from fact.worker.activities.describe import DescribeActivities
from fact.worker.pr_body import FOOTER_MARKER, PROJECT_TEMPLATE, full_body
from fact.worker.runners.base import RunnerCapabilities
from temporalio.exceptions import ApplicationError
from temporalio.testing import ActivityEnvironment

REPO = "acme/widget"
TASK = Task(key=f"gh:{REPO}#12", id="12", title="Add the widget", acceptance_criteria=["It works"])


class LocalClone:
    """A runner whose workspace is on this machine: the template is read from the clone's folder."""

    task_queue = "runner-test"

    @staticmethod
    def capabilities() -> RunnerCapabilities:
        return RunnerCapabilities(name="local", isolation="none")


def _spec(clone: Path) -> DescribeChangeSetInput:
    handle = WorkspaceHandle(run_id="r1", root=str(clone.parent), task_queue="runner-test", repos={REPO: str(clone)})
    return DescribeChangeSetInput(
        run_id="r1",
        handle=handle,
        repo=RepoCheckout(full_name=REPO, default_branch="main", branch="fact/gh-12"),
        task=TASK,
        title="feat(widget): add the widget",
        summary="Adds the widget.",
        assumptions=["Widgets are blue."],
    )


async def _describe(clone: Path) -> tuple[str, str]:
    """Describe the change set from `clone`, then return its title and the body the PR opens with."""
    described = await ActivityEnvironment().run(DescribeActivities(LocalClone()).describe_change_set, _spec(clone))
    return described.title, full_body(described.body, task=TASK, run_url="http://fact/runs/r1")  # as `open_pr` does


async def test_a_project_template_replaces_the_default_body_and_the_footer_stays(tmp_path: Path) -> None:
    template = tmp_path / "widget" / PROJECT_TEMPLATE
    template.parent.mkdir(parents=True)
    template.write_text("## Why\n\n$summary\n$assumptions\nFor $task_id: $task_title ($$5).\n", encoding="utf-8")

    title, body = await _describe(tmp_path / "widget")

    assert title == "feat(widget): add the widget"
    assert body.startswith(
        "## Why\n\nAdds the widget.\n\n## Assumptions\n\n- Widgets are blue.\n\nFor 12: Add the widget ($5).\n"
    )
    assert "## Task" not in body  # the default template's sections are gone
    assert body.endswith(f"---\n\n{FOOTER_MARKER}\n\nCloses {REPO}#12\n\n[fact run](http://fact/runs/r1)\n")


async def test_without_a_project_template_the_default_one_fills_the_body(tmp_path: Path) -> None:
    (tmp_path / "widget").mkdir()
    _, body = await _describe(tmp_path / "widget")
    assert body.startswith("Adds the widget.\n\n## Assumptions\n")
    assert f"## Task\n\n{REPO}#12: Add the widget\n\n### Acceptance criteria\n\n- [ ] It works\n" in body
    assert FOOTER_MARKER in body


async def test_a_template_with_an_unknown_placeholder_is_not_retried(tmp_path: Path) -> None:
    template = tmp_path / "widget" / PROJECT_TEMPLATE
    template.parent.mkdir(parents=True)
    template.write_text("$summary by $author\n", encoding="utf-8")
    with pytest.raises(ApplicationError, match=r"unknown placeholder \$author") as raised:
        await _describe(tmp_path / "widget")
    assert raised.value.non_retryable
