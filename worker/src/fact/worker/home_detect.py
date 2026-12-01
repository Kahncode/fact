"""
What onboarding's `detect` reads of a home repository on GitHub (`docs/spec/12-integrations.md`, Onboarding a project).

`read_home` asks, in order: whether the App reaches the repository and may push and open PRs there; whether it is
archived; whether a project is registered with it already (`registered`, from the API's registry); whether it has a
commit; whether an earlier run's onboarding PR is still open; whether its default branch has `.fact/project.yaml`,
and if so whether its `fact` range includes this version. It reads data only: nothing of the repository runs here.
The choices `configure` shows are prefilled from what it found.
"""

import base64
from collections.abc import Sequence
from dataclasses import dataclass

import httpx
from fact.core.github import GitHubApp, GitHubError, GitHubNotFoundError, split_full_name
from fact.core.onboarding import DetectHomeInput, Home, HomeState, OnboardingChoices
from fact.core.project_config import FACT_DIR, PROJECT_FILE, ConfigError, incompatible, parse_project_config
from fact.core.types import PRRef

NEEDED = {"contents": "write", "pull_requests": "write"}  # what fact needs to push the branch and open the PR
EMPTY_STATUSES = (404, 409)  # GitHub's answers for a ref of a repository with no commit


@dataclass(frozen=True)
class Registered:
    """A project of the registry: its name, home and status."""

    name: str
    home: str
    status: str


def registered_with(projects: Sequence[Registered], spec: DetectHomeInput) -> str | None:
    """Return the project registered with the home already: another one, or the subject itself once active."""
    for project in projects:
        if project.home.lower() != spec.home.lower():
            continue
        if project.name != spec.project or project.status == "active":
            return project.name
    return None


async def read_home(app: GitHubApp, spec: DetectHomeInput, projects: Sequence[Registered]) -> Home:
    """Read the home on GitHub and return where its onboarding stands."""
    owner, name = split_full_name(spec.home)
    base = {"home": spec.home, "default_branch": spec.default_branch}
    try:
        async with app.api_client(app.app_jwt()) as client:
            installation = (await client.get(f"/repos/{owner}/{name}/installation")).json()
    except GitHubNotFoundError:
        reason = f"The GitHub App cannot reach {spec.home}: install it on the repository."
        return Home(state=HomeState.UNREACHABLE, reason=reason, **base)
    granted = installation.get("permissions") or {}
    missing = sorted(k for k, v in NEEDED.items() if granted.get(k) != v)
    if missing:
        needs = ", ".join(f"{k}: {NEEDED[k]}" for k in missing)
        reason = f"The GitHub App may not push to {spec.home} or open PRs there: grant it {needs}."
        return Home(state=HomeState.NO_PUSH, reason=reason, **base)
    token = await app.installation_token(spec.home)
    async with app.api_client(token.token) as client:
        return await _read(client, spec, projects)


async def _read(client: httpx.AsyncClient, spec: DetectHomeInput, projects: Sequence[Registered]) -> Home:
    owner, name = split_full_name(spec.home)
    repo = (await client.get(f"/repos/{owner}/{name}")).json()
    branch = str(repo.get("default_branch") or spec.default_branch)
    base = {"home": spec.home, "default_branch": branch, "choices": OnboardingChoices(task_source=spec.home)}
    if repo.get("archived"):
        return Home(state=HomeState.ARCHIVED, reason=f"{spec.home} is archived: unarchive it to onboard it.", **base)
    if (project := registered_with(projects, spec)) is not None:
        reason = f"Project {project} is registered with {spec.home} already: open it at /projects/{project}."
        return Home(state=HomeState.REGISTERED, reason=reason, registered=project, **base)
    if not await _has_commit(client, owner, name, branch):
        return Home(state=HomeState.EMPTY, reason=f"{spec.home} is empty: fact's template alone starts it.", **base)
    if (pr := await _open_pr(client, owner, name, spec)) is not None:
        reason = f"The onboarding PR {pr.url} is open: waiting for it again."
        return Home(state=HomeState.PR_OPEN, reason=reason, pr=pr, **base)
    return await _fact_dir(client, spec, branch, base)


async def _has_commit(client: httpx.AsyncClient, owner: str, name: str, branch: str) -> bool:
    try:
        await client.get(f"/repos/{owner}/{name}/git/ref/heads/{branch}")
    except GitHubError as exc:
        if exc.status_code in EMPTY_STATUSES:
            return False
        raise
    return True


async def _open_pr(client: httpx.AsyncClient, owner: str, name: str, spec: DetectHomeInput) -> PRRef | None:
    params = {"state": "open", "head": f"{owner}:{spec.branch}"}
    pulls = (await client.get(f"/repos/{owner}/{name}/pulls", params=params)).json()
    if not pulls:
        return None
    pr = pulls[0]
    return PRRef(repo=spec.home, number=int(pr["number"]), url=str(pr["html_url"]), head_sha=str(pr["head"]["sha"]))


async def _fact_dir(client: httpx.AsyncClient, spec: DetectHomeInput, branch: str, base: dict) -> Home:
    owner, name = split_full_name(spec.home)
    path = f"{FACT_DIR}/{PROJECT_FILE}"
    try:
        found = (await client.get(f"/repos/{owner}/{name}/contents/{path}", params={"ref": branch})).json()
    except GitHubNotFoundError:
        return Home(state=HomeState.NO_FACT, reason=f"{spec.home} has no {path} on {branch}.", **base)
    text = base64.b64decode(found.get("content") or "").decode("utf-8", errors="replace")
    try:
        config = parse_project_config(text, path)
    except ConfigError as exc:  # the check in the sandbox reports it whole; the template fills nothing it has
        return Home(state=HomeState.FACT, reason=f"{path} on {branch} does not load: {exc}", **base)
    choices = OnboardingChoices(
        task_source=config.task_source.repo if config.task_source else None,
        runner_pool=config.runner_pool,
        harness=config.defaults.harness,
        model=config.defaults.model,
    )
    base = {**base, "choices": choices}
    if (mismatch := incompatible(config)) is not None:
        return Home(state=HomeState.FACT, reason=str(mismatch), range_ok=False, **base)
    return Home(state=HomeState.FACT, reason=f"{spec.home} has {path} on {branch}: checking it.", **base)
