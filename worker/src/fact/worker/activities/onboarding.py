"""
The control activities of the factory's `onboard` workflow (`docs/spec/12-integrations.md`, Onboarding a project).

- `detect_home`: read the home on GitHub and the project registry (`fact.worker.home_detect`), reported as the
  `detect` step: `passed`, or `needs_human` with the reason when the home ends the run.
- `seed_home`: give an empty home its first commit, a README on its default branch, through the contents API, so the
  onboarding branch has a base to open its PR on; a home that has a commit meanwhile is left as it is.
- `activate_project`: `POST /api/v1/projects/{project}/activate`, then close the onboarding task as completed
  (`POST /api/v1/tasks/{key}/close`), reported as the `activate` step. A home whose `.fact/project.yaml` the API
  cannot read or load (422) fails the step for good; one listing a repository none of the project's admins
  administers (409) ends the step `needs_human`, the project left `onboarding` (`Activated.refused`); GitHub not
  answering (503) is retried. Both calls are idempotent, so a retry is harmless.
- `repository_setup`: the setup checklist of the home and the repositories chosen for it
  (`fact.core.repository_setup`), reported as the `setup` step with the checklist in its outputs; it reads GitHub and
  always passes, as the checklist is advice only.

They hold the control worker's GitHub App; nothing of the repository runs here.
"""

import base64
from urllib.parse import quote

import httpx
from fact.core.activity_contract import ACTIVATE_PROJECT, DETECT_HOME, REPOSITORY_SETUP, SEED_HOME
from fact.core.enums import StepExecutor, StepOutcome
from fact.core.github import GitHubApp, GitHubError, split_full_name
from fact.core.github.setup_reads import repository_setup
from fact.core.logging import bind_run, get_logger
from fact.core.onboarding import (
    Activated,
    ActivateProjectInput,
    DetectHomeInput,
    Home,
    RepositorySetupInput,
    RepositorySetupResult,
    SeedHomeInput,
)
from fact.core.repository_setup import RepositorySetup, SetupStatus
from fact.worker.activities.task_status import permanent
from fact.worker.home_detect import Registered, read_home
from fact.worker.reporting import StepReporter
from temporalio import activity
from temporalio.exceptions import ApplicationError

log = get_logger(__name__)

API_PREFIX = "/api/v1"
UNPROCESSABLE = 422
CONFLICT = 409
SEED_MESSAGE = "Initial commit"


class OnboardingActivities:
    def __init__(self, github: GitHubApp | None, reporter: StepReporter, api_url: str, http: httpx.AsyncClient) -> None:
        self._github = github
        self._reporter = reporter
        self._base = api_url.rstrip("/") + API_PREFIX
        self._http = http

    def _app(self) -> GitHubApp:
        if self._github is None:
            msg = "this worker has no GitHub App: onboarding reads the home through the control worker's"
            raise ApplicationError(msg, non_retryable=True)
        return self._github

    async def _projects(self) -> list[Registered]:
        response = await self._http.get(f"{self._base}/projects")
        response.raise_for_status()
        return [Registered(p["name"], p["home_repo"], p.get("status", "active")) for p in response.json()]

    @activity.defn(name=DETECT_HOME)
    async def detect_home(self, spec: DetectHomeInput) -> Home:
        with bind_run(spec.run_id):
            inputs = {"home": spec.home, "branch": spec.branch}
            async with self._reporter.step(
                spec.run_id, spec.stage_id, StepExecutor.GITHUB, spec.attempt, inputs=inputs
            ) as step:
                try:
                    home = await read_home(self._app(), spec, await self._projects())
                except GitHubError as exc:
                    if permanent(exc):
                        raise ApplicationError(str(exc), non_retryable=True) from exc
                    raise
                step.log(home.reason)
                outcome = StepOutcome.NEEDS_HUMAN if home.ends else StepOutcome.PASSED
                step.finish(outcome, home.reason, outputs={"state": home.state, "pr": home.pr and home.pr.url})
            log.info("home_detected", home=spec.home, state=home.state)
            return home

    @activity.defn(name=SEED_HOME)
    async def seed_home(self, spec: SeedHomeInput) -> None:
        with bind_run(spec.run_id):
            app = self._app()
            owner, name = split_full_name(spec.home)
            token = await app.installation_token(spec.home)
            readme = base64.b64encode(f"# {name}\n".encode()).decode()
            body = {"message": SEED_MESSAGE, "content": readme, "branch": spec.default_branch}
            async with app.api_client(token.token) as client:
                try:
                    await client.get(f"/repos/{owner}/{name}/git/ref/heads/{spec.default_branch}")
                except GitHubError:
                    await client.put(f"/repos/{owner}/{name}/contents/README.md", json=body)
                    log.info("home_seeded", home=spec.home, branch=spec.default_branch)
                    return
            log.info("home_seed_skipped", home=spec.home)  # an earlier attempt made the commit

    @activity.defn(name=ACTIVATE_PROJECT)
    async def activate_project(self, spec: ActivateProjectInput) -> Activated:
        with bind_run(spec.run_id):
            reporting = self._reporter.step(spec.run_id, spec.stage_id, StepExecutor.GITHUB, spec.attempt)
            async with reporting as step:
                response = await self._http.post(f"{self._base}/projects/{quote(spec.project, safe='')}/activate")
                if response.status_code == UNPROCESSABLE:
                    detail = response.json().get("detail", response.text)
                    msg = f"{spec.project} cannot be activated: {detail}"
                    raise ApplicationError(msg, non_retryable=True)
                if response.status_code == CONFLICT:  # a repository its admins do not administer: a person fixes it
                    refused = f"{spec.project} cannot be activated: {response.json().get('detail', response.text)}"
                    step.log(refused)
                    step.finish(StepOutcome.NEEDS_HUMAN, refused)
                    log.info("project_activation_refused", project=spec.project, reason=refused)
                    return Activated(project=spec.project, status="onboarding", refused=refused)
                response.raise_for_status()
                status = str(response.json().get("status", "active"))
                close = f"{self._base}/tasks/{quote(spec.task_key, safe=':/')}/close"
                (await self._http.post(close, json={"reason": "completed"})).raise_for_status()
                step.finish(StepOutcome.PASSED, f"{spec.project} is {status}")
            log.info("project_activated", project=spec.project, status=status)
            return Activated(project=spec.project, status=status)

    @activity.defn(name=REPOSITORY_SETUP)
    async def repository_setup(self, spec: RepositorySetupInput) -> RepositorySetupResult:
        with bind_run(spec.run_id):
            names = list(dict.fromkeys([spec.home, *spec.repositories]))
            inputs = {"repositories": names, "task_repository": spec.task_repository}
            reporting = self._reporter.step(
                spec.run_id, spec.stage_id, StepExecutor.GITHUB, spec.attempt, inputs=inputs
            )
            async with reporting as step:
                app = self._github or "this worker has no GitHub App"
                setups = await repository_setup(
                    app, names, home=spec.home, task_repository=spec.task_repository, policy=spec.policy
                )
                for line in _advice_lines(setups):
                    step.log(line)
                outputs = {"repositories": [s.model_dump(mode="json") for s in setups]}
                step.finish(StepOutcome.PASSED, _summary(setups), outputs=outputs)
            return RepositorySetupResult(repositories=setups)


def _advice_lines(setups: list[RepositorySetup]) -> list[str]:
    return [
        f"{s.full_name}: {c.title}: {c.status}: {c.message} ({c.link})"
        for s in setups
        for c in s.checks
        if c.status is not SetupStatus.PASSED
    ]


def _summary(setups: list[RepositorySetup]) -> str:
    """Say how many checks have advice or could not be read; the checklist never stops the run."""
    checks = [c for s in setups for c in s.checks]
    advice = sum(c.status is SetupStatus.ADVICE for c in checks)
    unknown = sum(c.status is SetupStatus.UNKNOWN for c in checks)
    if not advice and not unknown:
        return f"Every setup check passed on {len(setups)} repositories."
    return f"Repository setup: {advice} to look at, {unknown} the App could not read (advice only)."
