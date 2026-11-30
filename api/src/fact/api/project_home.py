"""
Read a project's `.fact/project.yaml` and workflow files from its home repository on GitHub, through the GitHub App.

`POST /api/v1/projects` registers a project only once this works: the App can reach the home, and the file exists and
parses. `GET /api/v1/projects/{name}` reads the project-wide settings the same way when the project has no local
checkout, and `GET /api/v1/projects/{name}/workflows` its `.fact/workflows/*.yaml` and the `ChangeSet` steps its
`.fact/workflows/*.py` declare (`fact.api.workflow_steps`).
"""

import asyncio
from pathlib import Path

import httpx
from fact.api.workflow_steps import SOURCE_SUFFIX
from fact.core.github import GitHubApp, GitHubAppConfigError, GitHubError, GitHubNotFoundError
from fact.core.github import app as github_app
from fact.core.project_config import (
    FACT_DIR,
    PROJECT_FILE,
    ConfigError,
    ProjectConfig,
    load_project_config,
    parse_config,
    parse_project_config,
)
from fact.core.settings import ProjectRef, Settings, project_path
from fact.core.workflow_config import (
    WORKFLOW_SUFFIX,
    WORKFLOWS_DIR,
    WorkflowConfig,
    load_workflow_configs,
    workflow_config_files,
)

RAW = "application/vnd.github.raw+json"
PROJECT_YAML = f"{FACT_DIR}/{PROJECT_FILE}"


class HomeError(Exception):
    """The home's `.fact/project.yaml` cannot be read or used; the message says why, for a person."""


class HomeAccessError(HomeError):
    """The GitHub App cannot reach the home: not installed there, not configured, or GitHub failed."""


class HomeConfigError(HomeError):
    """The App reaches the home, but its `.fact/project.yaml` is missing or invalid."""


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
            raise HomeConfigError(msg) from exc
    return response.text


async def read_home_config(settings: Settings, home: str, app: GitHubApp | None = None) -> ProjectConfig:
    """
    Read and parse `.fact/project.yaml` on the home's default branch; `HomeError` says what is wrong.

    `HomeAccessError` when the App cannot read the home, `HomeConfigError` when the file is missing or invalid.
    """
    try:
        text = await _read_file(app or github_app.shared_app(settings), home)
    except GitHubAppConfigError as exc:
        msg = f"the GitHub App is not configured: {exc}"
        raise HomeAccessError(msg) from exc
    except (GitHubError, httpx.HTTPError) as exc:
        msg = f"cannot read {PROJECT_YAML} of {home}: {exc}"
        raise HomeAccessError(msg) from exc
    try:
        return parse_project_config(text, f"{home}:{PROJECT_YAML}")
    except ConfigError as exc:
        msg = f"{home}: {PROJECT_YAML} is invalid: {exc}"
        raise HomeConfigError(msg) from exc


async def project_settings(settings: Settings, ref: ProjectRef, app: GitHubApp | None = None) -> ProjectConfig:
    """Read the project-wide settings: from its local checkout when it has one, else its home's default branch."""
    path = project_path(ref)
    if path is None:
        return await read_home_config(settings, ref.home, app)
    try:
        return await asyncio.to_thread(load_project_config, path)
    except ConfigError as exc:
        raise HomeError(str(exc)) from exc


async def _read_workflow_files(app: GitHubApp, home: str, suffix: str = WORKFLOW_SUFFIX) -> dict[str, str]:
    """Return the text of each workflow file (`*<suffix>`) on the home's default branch, by its name less `suffix`."""
    folder = f"{FACT_DIR}/{WORKFLOWS_DIR}"
    token = await app.installation_token(home)
    async with app.api_client(token.token) as client:
        try:
            listing = (await client.get(f"/repos/{home}/contents/{folder}")).json()
        except GitHubNotFoundError:
            return {}
        names = sorted(
            item["name"]
            for item in listing
            if item["type"] == "file" and item["name"].endswith(suffix) and not item["name"].startswith("_")
        )
        texts = {}
        for name in names:
            response = await client.get(f"/repos/{home}/contents/{folder}/{name}", headers={"Accept": RAW})
            texts[name.removesuffix(suffix)] = response.text
    return texts


async def _home_workflows(settings: Settings, home: str) -> dict[str, WorkflowConfig]:
    try:
        texts = await _read_workflow_files(github_app.shared_app(settings), home)
    except GitHubAppConfigError as exc:
        msg = f"the GitHub App is not configured: {exc}"
        raise HomeError(msg) from exc
    except (GitHubError, httpx.HTTPError) as exc:
        msg = f"cannot read the workflow files of {home}: {exc}"
        raise HomeError(msg) from exc
    folder = f"{FACT_DIR}/{WORKFLOWS_DIR}"
    return {
        name: parse_config(text, f"{home}:{folder}/{name}{WORKFLOW_SUFFIX}", WorkflowConfig)
        for name, text in texts.items()
    }


async def project_workflows(settings: Settings, ref: ProjectRef) -> dict[str, WorkflowConfig]:
    """Read each workflow file's settings, by workflow name: from the local checkout when there is one, else GitHub."""
    path = project_path(ref)
    try:
        if path is None:
            return await _home_workflows(settings, ref.home)
        return load_workflow_configs(path)
    except ConfigError as exc:
        raise HomeError(str(exc)) from exc


def _local_sources(home_path: Path) -> dict[str, str]:
    folder = home_path / FACT_DIR / WORKFLOWS_DIR
    files = sorted(p for p in folder.glob(f"*{SOURCE_SUFFIX}") if not p.name.startswith("_"))
    return {p.name.removesuffix(SOURCE_SUFFIX): p.read_text("utf-8") for p in files}


async def project_workflow_sources(settings: Settings, ref: ProjectRef) -> dict[str, str]:
    """
    Read each workflow's code (`.fact/workflows/*.py`) by file name, as `project_workflows` reads the files beside it.

    `HomeError` says why they cannot be read.
    """
    path = project_path(ref)
    if path is not None:
        return await asyncio.to_thread(_local_sources, path)
    try:
        return await _read_workflow_files(github_app.shared_app(settings), ref.home, SOURCE_SUFFIX)
    except GitHubAppConfigError as exc:
        msg = f"the GitHub App is not configured: {exc}"
        raise HomeError(msg) from exc
    except (GitHubError, httpx.HTTPError) as exc:
        msg = f"cannot read the workflow code of {ref.home}: {exc}"
        raise HomeError(msg) from exc


async def config_texts(settings: Settings, ref: ProjectRef) -> tuple[str, dict[str, str]]:
    """
    Return the raw text of `.fact/project.yaml` and of each workflow file (by name), as `project_settings` reads them.

    From the local checkout when there is one, else the home's default branch. Raises what the reads raise.
    """
    path = project_path(ref)
    if path is None:
        app = github_app.shared_app(settings)
        return await _read_file(app, ref.home), await _read_workflow_files(app, ref.home)
    fact = path / FACT_DIR
    project = await asyncio.to_thread((fact / PROJECT_FILE).read_text, "utf-8")
    files = workflow_config_files(fact)
    workflows = {p.name.removesuffix(WORKFLOW_SUFFIX): p.read_text("utf-8") for p in files}
    return project, workflows
