"""
What both halves of the planning push activities share: a repository's clone, the write token, what no push may carry.

Each step that pushes asks for a write token of its own and revokes it through GitHub as soon as its pushes end,
pushed or not (`_push_token`): a token caught in the sandbox is worth nothing afterwards. Every push is checked for
secrets first (`git_push.check_secrets`) against what the runner holds (`held`, its settings' secrets), the read
tokens this process gave the run's commands (never one minted for the check) and the push's own write token: one of
those refuses it like a foreign push (`push_checkpoint_branch`; for `land_plan`, its `problem`), and a betterleaks finding
alone is pushed with a warning and a `secret_scrubbed` on the step (`StepContext.pushed_secrets`). A revocation
GitHub does not confirm is a warning on the step (`outputs.warning`), never a failed push: the token then lasts until
it expires.
"""

import time
from collections.abc import AsyncGenerator, Callable, Mapping
from contextlib import asynccontextmanager

from fact.core.git_inputs import CheckpointInput
from fact.core.held_secrets import process_held
from fact.core.plan_inputs import LandPlanInput
from fact.core.types import RepoCheckout
from fact.worker.activities.push_common import Clone, revoke_push_token
from fact.worker.git_push import took
from fact.worker.reporting import StepContext, StepReporter
from fact.worker.run_github import RunGitHub
from fact.worker.runners.base import Runner
from fact.worker.workspace_git import WorkspaceGit


class PlanClones:
    """Without `github` the push gets no token: only a remote needing none (a local bare repository) takes it."""

    def __init__(
        self,
        runner: Runner,
        github: RunGitHub | None,
        reporter: StepReporter,
        held: Callable[[], Mapping[str, str]] = process_held,
    ) -> None:
        self._runner = runner
        self._github = github
        self._reporter = reporter
        self._held = held  # the secrets the runner holds (its settings'), which no push may carry

    def _run_held(self, run_id: str) -> dict[str, str]:
        """
        Return what no push of the run may carry: the runner's secrets and its read tokens (the push adds its own).

        Only the read tokens this process gave the run's commands (`RunGitHub.held_tokens`): one minted now would be
        one the sandbox never saw, so none is asked for.
        """
        held = dict(self._held())
        tokens = self._github.held_tokens(run_id) if self._github is not None else []
        for number, token in enumerate(tokens, start=1):
            held["GitHub token (read)" if number == 1 else f"GitHub token (read, {number})"] = token
        return held

    def _clone(self, spec: CheckpointInput | LandPlanInput, repo: RepoCheckout) -> Clone | None:
        worktree = spec.handle.repos.get(repo.full_name)
        if worktree is None:
            return None
        return Clone(repo=repo, git=WorkspaceGit(self._runner, spec.handle, worktree))

    @asynccontextmanager
    async def _push_token(self, run_id: str, full_names: list[str], step: StepContext) -> AsyncGenerator[str | None]:
        """Yield a write token for the block's pushes, revoked when it ends, pushed or not; None without `github`."""
        if self._github is None:
            yield None
            return
        started = time.monotonic()
        token = await self._github.token(run_id, full_names, "write")
        step.log(f"got the push's token in {took(started)}")
        try:
            yield token
        finally:
            started = time.monotonic()
            await revoke_push_token(self._github, token, step)
            step.log(f"revoked the push's token in {took(started)}")
