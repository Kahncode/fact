"""
Read a project's `.fact/project.yaml` from its home repository on GitHub, through the GitHub App.

New project asks whether a repository's default branch has the file (`has_project_file`, through
`GET /api/v1/github/repositories/{owner}/{name}/config`), to hide the template's options for one that has. `GET /api/v1/projects/{project}` reads the project-wide settings the same way when the project has no local
checkout (once, with the text its line ranges come from: `project_settings_text`). Its workflow files, with those of the
base it extends, are `fact.api.workflow_files`'s.
"""

import asyncio

import httpx
from fact.core.config_files import ConfigError
from fact.core.factory_project import is_factory
from fact.core.github import GitHubApp, GitHubAppConfigError, GitHubError, GitHubNotFoundError
from fact.core.github import app as github_app
from fact.core.project_config import FACT_DIR, PROJECT_FILE, ProjectConfig, for_project, parse_project_config
from fact.core.settings import Settings, project_path
from fact.core.settings_sections import ProjectRef

RAW = "application/vnd.github.raw+json"
PROJECT_YAML = f"{FACT_DIR}/{PROJECT_FILE}"


class HomeError(Exception):
    """The home's `.fact/project.yaml` cannot be read or used; the message says why, for a person."""


class HomeAccessError(HomeError):
    """The GitHub App cannot reach the home: not installed there, not configured, or GitHub failed."""


class HomeConfigError(HomeError):
    """The home (or the checkout) is read, but its `.fact/project.yaml` is missing or invalid: the project's to fix."""


class HomeNoConfigError(HomeConfigError):
    """The home's default branch has no `.fact/project.yaml`: a project not set up yet."""


async def _read_file(app: GitHubApp, home: str) -> str:
    try:
        token = await app.installation_token(home)
    except GitHubNotFoundError as exc:
        msg = f"the GitHub App cannot reach {home}: install it on the repository (or check the name)"
        raise HomeAccessError(msg) from exc
    async with app.api_client(token.token) as client:
        try:
            response = await client.get(f"/repos/{home}/contents/{PROJECT_YAML}", headers={"Accept": RAW})
        except GitHubNotFoundError as exc:
            msg = f"{home} has no {PROJECT_YAML} on its default branch"
            raise HomeNoConfigError(msg) from exc
    return response.text


async def _home_text(settings: Settings, home: str, app: GitHubApp | None) -> str:
    try:
        return await _read_file(app or github_app.shared_app(settings), home)
    except GitHubAppConfigError as exc:
        msg = f"the GitHub App is not configured: {exc}"
        raise HomeAccessError(msg) from exc
    except (GitHubError, httpx.HTTPError) as exc:
        msg = f"cannot read {PROJECT_YAML} of {home}: {exc}"
        raise HomeAccessError(msg) from exc


def _parse_home(text: str, home: str) -> ProjectConfig:
    try:
        return parse_project_config(text, f"{home}:{PROJECT_YAML}")
    except ConfigError as exc:
        msg = f"{home}: {PROJECT_YAML} is invalid: {exc}"
        raise HomeConfigError(msg) from exc


async def read_home_config(settings: Settings, home: str, app: GitHubApp | None = None) -> ProjectConfig:
    """
    Read and parse `.fact/project.yaml` on the home's default branch; `HomeError` says what is wrong.

    `HomeAccessError` when the App cannot read the home, `HomeConfigError` when the file is missing or invalid.
    """
    return _parse_home(await _home_text(settings, home, app), home)


async def has_project_file(settings: Settings, home: str, app: GitHubApp | None = None) -> bool:
    """
    Whether the home's default branch has `.fact/project.yaml` (New project then asks none of the template's options).

    Only whether it is there, not whether it parses: onboarding's `check` says that. `HomeAccessError` when the App
    cannot read the home.
    """
    try:
        await _home_text(settings, home, app)
    except HomeConfigError:
        return False
    return True


async def project_settings_text(
    settings: Settings, ref: ProjectRef, app: GitHubApp | None = None
) -> tuple[ProjectConfig, str]:
    """Read the project-wide settings and the text they were parsed from: the checkout's file, else the home's."""
    path = project_path(ref)
    if path is None:
        text = await _home_text(settings, ref.home, app)
        return for_project(ref.name, _parse_home(text, ref.home), settings), text
    file = path / FACT_DIR / PROJECT_FILE
    try:
        text = await asyncio.to_thread(file.read_text, "utf-8")
    except FileNotFoundError as exc:
        msg = f"{file}: no such file"
        raise HomeConfigError(msg) from exc
    except OSError as exc:
        msg = f"{file}: cannot read file: {exc}"
        raise HomeError(msg) from exc
    try:
        config = parse_project_config(text, str(file), factory=is_factory(ref.name))
        return for_project(ref.name, config, settings), text
    except ConfigError as exc:
        raise HomeConfigError(str(exc)) from exc


async def project_settings(settings: Settings, ref: ProjectRef, app: GitHubApp | None = None) -> ProjectConfig:
    """Read the project-wide settings: from its local checkout when it has one, else its home's default branch."""
    return (await project_settings_text(settings, ref, app))[0]
