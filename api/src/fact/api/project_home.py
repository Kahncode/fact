"""
Read a project's `.fact/project.yaml` and workflow files from its home repository on GitHub, through the GitHub App.

New project asks whether a repository's default branch has the file (`has_project_file`, through
`GET /api/v1/github/repositories/{owner}/{name}/config`), to hide the template's options for one that has. `GET /api/v1/projects/{project}` reads the project-wide settings the same way when the project has no local
checkout (once, with the text its line ranges come from: `project_settings_text`), and
`GET /api/v1/projects/{project}/workflows` its `.fact/workflows/*.yaml` and `*.py` (`workflow_files`: one listing, then
every file in parallel), whose code says the `ChangeSet` steps they declare (`fact.api.workflow_steps`).
"""

import asyncio
from dataclasses import dataclass
from pathlib import Path

import httpx
from fact.api.workflow_steps import SOURCE_SUFFIX
from fact.core.config_files import ConfigError, parse_config
from fact.core.factory_project import is_factory
from fact.core.github import GitHubApp, GitHubAppConfigError, GitHubError, GitHubNotFoundError
from fact.core.github import app as github_app
from fact.core.project_config import FACT_DIR, PROJECT_FILE, ProjectConfig, for_project, parse_project_config
from fact.core.settings import Settings, project_path
from fact.core.settings_sections import ProjectRef
from fact.core.workflow_config import WORKFLOW_SUFFIX, WORKFLOWS_DIR, WorkflowConfig

RAW = "application/vnd.github.raw+json"
PROJECT_YAML = f"{FACT_DIR}/{PROJECT_FILE}"
WORKFLOWS_FOLDER = f"{FACT_DIR}/{WORKFLOWS_DIR}"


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


@dataclass(frozen=True)
class WorkflowFiles:
    """The text of each workflow's settings (`*.yaml`) and code (`*.py`) under `.fact/workflows/`, by name."""

    where: str  # the home (`owner/repo`) or the checkout they were read from, naming them in errors
    configs: dict[str, str]
    sources: dict[str, str]


def _wanted(name: str) -> bool:
    return name.endswith((WORKFLOW_SUFFIX, SOURCE_SUFFIX)) and not name.startswith("_")


def _split(where: str, texts: dict[str, str]) -> WorkflowFiles:
    def by(suffix: str) -> dict[str, str]:
        return {n.removesuffix(suffix): t for n, t in sorted(texts.items()) if n.endswith(suffix)}

    return WorkflowFiles(where, by(WORKFLOW_SUFFIX), by(SOURCE_SUFFIX))


async def _home_workflow_files(app: GitHubApp, home: str) -> WorkflowFiles:
    """List `.fact/workflows/` on the home's default branch once, then read its files in parallel."""
    token = await app.installation_token(home)
    async with app.api_client(token.token) as client:
        try:
            listing = (await client.get(f"/repos/{home}/contents/{WORKFLOWS_FOLDER}")).json()
        except GitHubNotFoundError:
            return WorkflowFiles(home, {}, {})
        names = [item["name"] for item in listing if item["type"] == "file" and _wanted(item["name"])]
        responses = await asyncio.gather(
            *(client.get(f"/repos/{home}/contents/{WORKFLOWS_FOLDER}/{n}", headers={"Accept": RAW}) for n in names)
        )
    return _split(home, {name: r.text for name, r in zip(names, responses, strict=True)})


def _local_workflow_files(home_path: Path) -> WorkflowFiles:
    folder = home_path / WORKFLOWS_FOLDER
    files = [p for p in folder.glob("*") if p.is_file() and _wanted(p.name)] if folder.is_dir() else []
    return _split(str(home_path), {p.name: p.read_text("utf-8") for p in files})


async def workflow_files(settings: Settings, ref: ProjectRef) -> WorkflowFiles:
    """Read the workflow files: from the local checkout when there is one, else the home's default branch."""
    path = project_path(ref)
    try:
        if path is not None:
            return await asyncio.to_thread(_local_workflow_files, path)
        return await _home_workflow_files(github_app.shared_app(settings), ref.home)
    except GitHubAppConfigError as exc:
        msg = f"the GitHub App is not configured: {exc}"
        raise HomeError(msg) from exc
    except (GitHubError, httpx.HTTPError, OSError) as exc:
        msg = f"cannot read the workflow files of {path or ref.home}: {exc}"
        raise HomeError(msg) from exc


def parse_workflows(files: WorkflowFiles) -> dict[str, WorkflowConfig]:
    """Parse each workflow's settings file, by workflow name; `HomeError` names an invalid one."""
    try:
        return {
            name: parse_config(text, f"{files.where}:{WORKFLOWS_FOLDER}/{name}{WORKFLOW_SUFFIX}", WorkflowConfig)
            for name, text in files.configs.items()
        }
    except ConfigError as exc:
        raise HomeError(str(exc)) from exc


async def project_workflows(settings: Settings, ref: ProjectRef) -> dict[str, WorkflowConfig]:
    """Read each workflow file's settings, by workflow name: from the local checkout when there is one, else GitHub."""
    return parse_workflows(await workflow_files(settings, ref))
