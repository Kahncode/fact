"""
A `github` pool's job, a component of the run (`docs/spec/09-runners-and-harnesses.md`, GitHub runners).

On a `github` pool (`RunInput.runner_workflow` set) the run has no pool of runners: before its first workspace it
dispatches the project's runner workflow (`dispatch`, the `dispatch_github_runner` control activity, which records the
Actions run for the job's OIDC exchange), and every workspace activity goes to the run's own queue
(`runner-github-<run_id>`, `queue`), which only that job polls. At the run's end, stopped included, the Actions run
is cancelled (`cancel`, best effort; stopped while the dispatch was in flight, it is looked up by its name): the job's VM goes with it, so the run tears nothing down there.

`GitHubRunnerSteps` uses the run's `input` and `activity`.
"""

from typing import TYPE_CHECKING

from temporalio import workflow
from temporalio.exceptions import ActivityError

with workflow.unsafe.imports_passed_through():
    from fact.core.activity_contract import (
        CANCEL_GITHUB_RUNNER,
        DISPATCH_GITHUB_RUNNER,
        CancelGitHubRunnerInput,
        DispatchGitHubRunnerInput,
        github_runner_queue,
    )
    from fact.sdk.component import Component

if TYPE_CHECKING:
    from fact.sdk.run import Run


class GitHubRunnerSteps(Component):
    def __init__(self, run: Run) -> None:
        super().__init__(run)
        self.actions_run_id: int | None = None  # the run's job, once dispatched, until cancelled
        self.dispatching = False  # a dispatch was started and has not recorded its Actions run

    @property
    def enabled(self) -> bool:
        """Whether the run is on a `github` pool."""
        return self.run.input.runner_workflow is not None

    @property
    def queue(self) -> str | None:
        """The queue the run's job polls, None on a pool with runners of its own."""
        return github_runner_queue(self.run.input.run_id) if self.enabled else None

    def _home(self) -> tuple[str, str]:
        """Return the run's home repository, where its job runs, and its default branch."""
        run_input = self.run.input
        home = run_input.home_repo
        repo = next((r for r in run_input.repos if home is None or r.full_name.lower() == home.lower()), None)
        if repo is None:
            msg = f"run {run_input.run_id} has no home repository to dispatch its job in"
            raise RuntimeError(msg)
        return repo.full_name, repo.default_branch

    async def dispatch(self) -> None:
        """Dispatch the run's job once, before its first workspace; nothing on another pool."""
        if not self.enabled or self.actions_run_id is not None:
            return
        repository, ref = self._home()
        spec = DispatchGitHubRunnerInput(
            run_id=self.run.input.run_id, repository=repository, ref=ref, workflow=self.run.input.runner_workflow or ""
        )
        self.dispatching = True
        self.actions_run_id = await self.run.activity(DISPATCH_GITHUB_RUNNER, spec, int)
        self.dispatching = False

    async def cancel(self) -> None:
        """
        Cancel the run's job, if it has one; best effort, as an Actions run ends by itself within GitHub's limit.

        A dispatch cut short (the run stopped while it was in flight) may still have created the job: the cancel then
        looks it up by its name.
        """
        if self.actions_run_id is None and not self.dispatching:
            return
        repository, _ = self._home()
        spec = CancelGitHubRunnerInput(
            run_id=self.run.input.run_id,
            repository=repository,
            actions_run_id=self.actions_run_id,
            workflow=self.run.input.runner_workflow or "",
        )
        try:
            await self.run.activity(CANCEL_GITHUB_RUNNER, spec, type(None))
        except ActivityError as exc:
            workflow.logger.warning("cancelling the job of run %s failed: %s", spec.run_id, exc.cause or exc)
            return
        self.actions_run_id = None
        self.dispatching = False
