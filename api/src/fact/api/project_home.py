"""
Read a project's `.fact/project.yaml` from its home repository on GitHub, through the GitHub App.

`POST /api/v1/projects` registers a project only once this works: the App can reach the home, and the file exists and
parses. `GET /api/v1/projects/{name}` reads the project-wide settings the same way when the project has no local
checkout.
"""

import httpx
from fact.core.github import GitHubApp, GitHubAppConfigError, GitHubError, GitHubNotFoundError
from fact.core.github import app as github_app
from fact.core.project_config import (
    FACT_DIR,
    PROJECT_FILE,
    ConfigError,
    ProjectConfig,
    load_project_config,
    parse_project_config,
)
from fact.core.settings import ProjectRef, Settings, project_path

RAW = "application/vnd.github.raw+json"
PROJECT_YAML = f"{FACT_DIR}/{PROJECT_FILE}"


class HomeError(Exception):
    """The home's `.fact/project.yaml` cannot be read or used; the message says why, for a person."""


async def _read_file(app: GitHubApp, home: str) -> str:
    try:
        token = await app.installation_token(home)
    except GitHubNotFoundError as exc:
        msg = f"the GitHub App cannot reach {home}: install it on the repository (or check the name)"
        raise HomeError(msg) from exc
    async with app.api_client(token.token) as client:
        try:
            response = await client.get(f"/repos/{home}/contents/{PROJECT_YAML}", headers={"Accept": RAW})
        except GitHubNotFoundError as exc:
            msg = f"{home} has no {PROJECT_YAML} on its default branch"
            raise HomeError(msg) from exc
    return response.text


async def read_home_config(settings: Settings, home: str, app: GitHubApp | None = None) -> ProjectConfig:
    """Read and parse `.fact/project.yaml` on the home's default branch; `HomeError` says what is wrong."""
    try:
        text = await _read_file(app or github_app.shared_app(settings), home)
    except GitHubAppConfigError as exc:
        msg = f"the GitHub App is not configured: {exc}"
        raise HomeError(msg) from exc
    except (GitHubError, httpx.HTTPError) as exc:
        msg = f"cannot read {PROJECT_YAML} of {home}: {exc}"
        raise HomeError(msg) from exc
    try:
        return parse_project_config(text, f"{home}:{PROJECT_YAML}")
    except ConfigError as exc:
        msg = f"{home}: {PROJECT_YAML} is invalid: {exc}"
        raise HomeError(msg) from exc


async def project_settings(settings: Settings, ref: ProjectRef) -> ProjectConfig:
    """Read the project-wide settings: from its local checkout when it has one (as every reader does), else GitHub."""
    path = project_path(ref)
    if path is None:
        return await read_home_config(settings, ref.home)
    try:
        return load_project_config(path)
    except ConfigError as exc:
        raise HomeError(str(exc)) from exc
