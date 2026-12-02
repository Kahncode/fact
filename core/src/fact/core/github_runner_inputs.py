"""
The inputs of `dispatch_github_runner` and `cancel_github_runner`: a run's GitHub Actions job on a `github` pool.

`docs/spec/09-runners-and-harnesses.md`, GitHub runners: the control zone dispatches the project's runner workflow in
the run's home repository, on its default branch, once per run, and cancels the Actions run at the run's end. Nothing
here is a secret: dispatch inputs are public on a public repository.
"""

from pydantic import BaseModel, ConfigDict


class DispatchGitHubRunnerInput(BaseModel):
    """Dispatch `workflow` (a file under `.github/workflows/`) of `repository` on `ref` for run `run_id`."""

    model_config = ConfigDict(frozen=True)

    run_id: str
    repository: str  # `owner/repo`: the run's home, where the job runs
    ref: str  # its default branch: the only ref whose runner workflow gets credentials
    workflow: str


class CancelGitHubRunnerInput(BaseModel):
    """
    Cancel Actions run `actions_run_id` of `repository`, run `run_id`'s job, unless it already completed.

    `actions_run_id` is None when the run was stopped while its dispatch was in flight: the run's Actions run of
    `workflow` is then looked up by its name, as the dispatch may have created it.
    """

    model_config = ConfigDict(frozen=True)

    run_id: str
    repository: str
    actions_run_id: int | None
    workflow: str = ""
