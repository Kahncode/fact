"""Pure helpers behind opening the change set, its PR text and the assumptions: no I/O, safe in workflow code."""

from fact.core.change_set_inputs import OpenChangeSetInput, PRDescription
from fact.core.classification import Classification
from fact.core.git_inputs import PushBranchInput
from fact.core.types import RepoCheckout, RunInput, StepResult, Task, WorkspaceHandle
from temporalio.exceptions import ApplicationError

COMMIT_TYPES = {"feature": "feat", "chore": "chore", "bug": "fix"}


def change_set_input(  # noqa: PLR0913 - what the PR is made of
    run: RunInput,
    handle: WorkspaceHandle,
    description: PRDescription,
    *,
    classification: Classification | None = None,
    attempt: int = 1,
    repo: RepoCheckout | None = None,
    closes: bool = True,
) -> OpenChangeSetInput:
    """
    Build the input of `open_change_set` for `repo` (the run's first), on the branch the workspace checked out.

    `closes`: merging the PR does the task (`OpenChangeSetInput.closes`).
    """
    repo = repo or first_repo(run)
    return OpenChangeSetInput(
        run_id=run.run_id,
        task=run.task,
        handle=handle,
        branch=handle.branches.get(repo.full_name, repo.branch),
        title=description.title,
        body=description.body,
        classification=classification,
        run_url=run.run_url,
        attempt=attempt,
        repo=repo.full_name,
        closes=closes,
    )


def first_repo(run: RunInput) -> RepoCheckout:
    """Return the repository the change set's PR is opened in (single repository in v0)."""
    if not run.repos:
        msg = "the run has no repositories"
        raise ApplicationError(msg, non_retryable=True)
    return run.repos[0]


def push_input(run: RunInput, change_set: OpenChangeSetInput, attempt: int) -> PushBranchInput:
    """Build the input of `push_branch` for the change set's branch, in its repository."""
    repo = next((r for r in run.repos if r.full_name == change_set.repo), None) or first_repo(run)
    return PushBranchInput(
        run_id=run.run_id,
        handle=change_set.handle,
        repo=repo.full_name,
        branch=change_set.branch,
        default_branch=repo.default_branch,
        attempt=attempt,
    )


def default_title(task: Task) -> str:
    """
    Return a conventional commit subject for the task, such as `feat: <title>`.

    No scope: it names the code area a change touches, which workflow code can't know; the PR body links the task.
    """
    return f"{COMMIT_TYPES.get(task.type, 'feat')}: {task.title}"


def text_output(result: StepResult, key: str) -> str | None:
    """Return a non-blank string output of an agent step, stripped, such as its PR `title` or `summary`."""
    value = result.outputs.get(key)
    return value.strip() if isinstance(value, str) and value.strip() else None


def assumptions_output(result: StepResult) -> list[str]:
    """Return the non-blank `assumptions` an agent step answered, stripped; [] when it gave none."""
    value = result.outputs.get("assumptions")
    if not isinstance(value, list):
        return []
    return [a.strip() for a in value if isinstance(a, str) and a.strip()]


def spec_ambiguous_output(result: StepResult) -> bool:
    """Return whether an agent step answered `spec_ambiguous: true`; anything else is False."""
    return result.outputs.get("spec_ambiguous") is True
