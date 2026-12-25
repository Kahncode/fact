"""
`open_change_set`: open or update the PR of the branch `push_branch` pushed, as a `github` step in stage `open_pr`.

Its title and body are the `describe` slot's; the framework adds `## Review` once classified, and its footer.

It reads the branch's head from GitHub, never from the run's clone: this is the control zone.

`update_change_set`: give the PRs already open a new title and description, as another step in stage `open_pr`.

`label_change_set`: label each PR with its classification and re-render its description with `## Review`, as a
`github` step whose outputs hold the classification.
"""

from fact.core.activity_contract import LABEL_CHANGE_SET, OPEN_CHANGE_SET, UPDATE_CHANGE_SET
from fact.core.change_set_inputs import LabelChangeSetInput, OpenChangeSetInput, UpdateChangeSetInput
from fact.core.enums import StepExecutor, StepOutcome
from fact.core.github import AUTO_MERGE_LABEL, NEEDS_REVIEW_LABEL, GitHubAccess, GitHubError
from fact.core.types import PRRef, WorkspaceHandle
from fact.worker.pr_body import full_body
from fact.worker.pull_requests import (
    branch_head,
    open_or_update_pr,
    repo_info,
    swap_label,
    update_pr_body,
    update_pr_text,
)
from fact.worker.reporting import StepContext, StepReporter
from temporalio import activity
from temporalio.exceptions import ApplicationError

OPEN_PR_STAGE = "open_pr"
PERMANENT_STATUSES = frozenset({401, 404, 422})  # bad credentials, App or branch missing, PR rejected (no commits)


def _non_retryable(message: str) -> ApplicationError:
    return ApplicationError(message, non_retryable=True)


def _body(spec: OpenChangeSetInput) -> str:
    """Return the `describe` slot's body, with the framework's `## Review` (once classified) and footer."""
    return full_body(
        spec.body,
        task=spec.task,
        run_url=spec.run_url,
        classification=spec.classification,
        pr_count=1,  # single-repo in v0: one PR is the whole change set
    )


def _single_repo(handle: WorkspaceHandle) -> str:
    """Return the run's one repository, by name: its path in the handle is the workspace zone's, never opened here."""
    if len(handle.repos) != 1:
        msg = f"open_change_set supports one repository in v0, the workspace has {len(handle.repos)}"
        raise _non_retryable(msg)
    return next(iter(handle.repos))


class ChangeSetActivities:
    """Control zone only: holds the GitHub App."""

    def __init__(self, github: GitHubAccess | None, reporter: StepReporter) -> None:
        self._github = github
        self._reporter = reporter

    @activity.defn(name=OPEN_CHANGE_SET)
    async def open_change_set(self, spec: OpenChangeSetInput) -> list[PRRef]:
        async with self._reporter.step(spec.run_id, OPEN_PR_STAGE, StepExecutor.GITHUB, spec.attempt) as step:
            try:
                pr = await self._open(spec, step)
            except GitHubError as exc:
                if exc.status_code in PERMANENT_STATUSES:
                    raise _non_retryable(str(exc)) from exc
                raise
            step.finish(StepOutcome.PASSED, pr.url, outputs={"prs": [pr.model_dump()]})
        return [pr]

    @activity.defn(name=UPDATE_CHANGE_SET)
    async def update_change_set(self, spec: UpdateChangeSetInput) -> None:
        """Update each PR by its number, so one merged or closed meanwhile is never opened again."""
        change_set = spec.change_set
        async with self._reporter.step(spec.run_id, OPEN_PR_STAGE, StepExecutor.GITHUB, change_set.attempt) as step:
            github = self._app()
            try:
                for pr in spec.prs:
                    token = await github.installation_token(pr.repo)
                    async with github.api_client(token.token) as client:
                        await update_pr_text(client, pr.repo, pr.number, change_set.title, _body(change_set))
                    step.log(f"{pr.url}: title and description updated")
            except GitHubError as exc:
                if exc.status_code in PERMANENT_STATUSES:
                    raise _non_retryable(str(exc)) from exc
                raise
            urls = ", ".join(pr.url for pr in spec.prs)
            step.finish(StepOutcome.PASSED, urls, outputs={"prs": [pr.model_dump() for pr in spec.prs]})

    @activity.defn(name=LABEL_CHANGE_SET)
    async def label_change_set(self, spec: LabelChangeSetInput) -> None:
        classification = spec.change_set.classification
        if classification is None:
            msg = "label_change_set needs a classified change set"
            raise _non_retryable(msg)
        add, remove = (AUTO_MERGE_LABEL, NEEDS_REVIEW_LABEL)
        if classification.route == "human_review":
            add, remove = remove, add
        async with self._reporter.step(spec.run_id, spec.stage_id, StepExecutor.GITHUB, spec.attempt) as step:
            github = self._app()
            try:
                for pr in spec.prs:
                    token = await github.installation_token(pr.repo)
                    async with github.api_client(token.token) as client:
                        await update_pr_body(client, pr.repo, pr.number, _body(spec.change_set))
                        await swap_label(client, pr.repo, pr.number, add, remove)
                    step.log(f"{pr.url}: {add}")
            except GitHubError as exc:
                if exc.status_code in PERMANENT_STATUSES:
                    raise _non_retryable(str(exc)) from exc
                raise
            summary = f"{classification.route}: " + ("; ".join(classification.reasons) or "no signal")
            step.finish(StepOutcome.PASSED, summary, outputs={"classification": classification.model_dump(mode="json")})

    def _app(self) -> GitHubAccess:
        if self._github is None:
            msg = "GitHub App not configured: set FACT_GITHUB_APP_ID and FACT_GITHUB_APP_PRIVATE_KEY_PATH"
            raise _non_retryable(msg)
        return self._github

    async def _open(self, spec: OpenChangeSetInput, step: StepContext) -> PRRef:
        github = self._app()
        full_name = _single_repo(spec.handle)
        token = await github.installation_token(full_name)
        async with github.api_client(token.token) as client:
            repo = await repo_info(client, full_name)
            if spec.branch == repo.default_branch:
                msg = f"refusing a PR from {spec.branch!r}: it is the repository's default branch"
                raise _non_retryable(msg)
            sha = await branch_head(client, full_name, spec.branch)
            step.log(f"{full_name} {spec.branch} is at {sha}")
            pr = await open_or_update_pr(client, repo, branch=spec.branch, title=spec.title, body=_body(spec))
        step.log(f"{'opened' if pr.created else 'updated'} PR #{pr.number}: {pr.url}")
        return PRRef(repo=full_name, number=pr.number, url=pr.url, head_sha=sha)
