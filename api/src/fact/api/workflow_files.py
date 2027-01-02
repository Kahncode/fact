"""
A project's workflow files as its runs use them: its own `.fact/workflows/` laid over those of the base it extends.

`workflow_files` reads `*.yaml` (settings) and `*.py` (code) from the project's local checkout when there is one, else
its home's default branch (one listing, then every file in parallel). With `extends` in its `.fact/project.yaml`
(`fact.core.project_extends`) the base's files come first and a project file of the same name replaces one whole, as the
worker combines them (`fact.sdk.extends`), so they are known with no runner connected:

- `stock`: fact's own `.fact/` beside this API. For the minutes an upgrade takes, a runner may still serve the
  previous version's;
- a repository at a ref: read from GitHub through the App's installation of the home's own account, as a runner's
  `base-token` is (`fact.api.routers.runner_bases`), else as a public repository.

Settings lists them (`GET /api/v1/projects/{project}/workflows`), a start takes its workflow's stage settings from them
(`fact.api.run_start`), and the repository setup checklist reads how they merge.
"""

import asyncio
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

import httpx
from fact.api.github_errors import reason_of
from fact.api.project_home import RAW, HomeConfigError, HomeError, project_settings
from fact.api.workflow_steps import SOURCE_SUFFIX
from fact.core.config_files import ConfigError, parse_config
from fact.core.factory_sha import UNKNOWN, factory_sha
from fact.core.github import GitHubApp, GitHubAppConfigError, GitHubError, GitHubNotFoundError
from fact.core.github import app as github_app
from fact.core.github.run_access import PERMISSIONS
from fact.core.logging import get_logger
from fact.core.project_config import FACT_DIR, ProjectConfig
from fact.core.project_extends import STOCK, Extends, ExtendsConfig
from fact.core.settings import REPO_ROOT, Settings, project_path
from fact.core.settings_sections import ProjectRef
from fact.core.workflow_config import WORKFLOW_SUFFIX, WORKFLOWS_DIR, WorkflowConfig
from pydantic import BaseModel

log = get_logger(__name__)

WORKFLOWS_FOLDER = f"{FACT_DIR}/{WORKFLOWS_DIR}"


class WorkflowBase(BaseModel):
    """Where a workflow file of a project's base is, for a link to it."""

    name: str  # `stock` (fact's own), else the base's `owner/repo`
    repo: str  # the `owner/repo` holding it
    ref: str


@dataclass(frozen=True)
class WorkflowFiles:
    """The text of each workflow's settings (`*.yaml`) and code (`*.py`), by name, and the base those not its own are of."""

    where: str  # the home (`owner/repo`) or the checkout they were read from, naming them in errors
    configs: dict[str, str]
    sources: dict[str, str]
    base: WorkflowBase | None = None
    base_folder: str = FACT_DIR  # the base's `.fact/` folder in its repository
    from_base: frozenset[str] = field(default_factory=frozenset)  # the file names (`standard.yaml`) the base gives

    def base_of(self, file: str) -> WorkflowBase | None:
        """Return the base `file` comes from, None for the project's own."""
        return self.base if file in self.from_base else None

    def path_of(self, file: str) -> str:
        """Return `file`'s path in the repository it comes from: the home, or the base's."""
        return f"{self.base_folder if self.base_of(file) else FACT_DIR}/{WORKFLOWS_DIR}/{file}"


def _wanted(name: str) -> bool:
    return name.endswith((WORKFLOW_SUFFIX, SOURCE_SUFFIX)) and not name.startswith("_")


async def _remote_texts(client: httpx.AsyncClient, repo: str, folder: str, ref: str | None = None) -> dict[str, str]:
    """List `folder` of `repo` at `ref` (its default branch) once, then read its files in parallel; none without it."""
    params = {"ref": ref} if ref is not None else {}
    try:
        listing = (await client.get(f"/repos/{repo}/contents/{folder}", params=params)).json()
    except GitHubNotFoundError:
        return {}
    names = [item["name"] for item in listing if item["type"] == "file" and _wanted(item["name"])]
    responses = await asyncio.gather(
        *(client.get(f"/repos/{repo}/contents/{folder}/{n}", params=params, headers={"Accept": RAW}) for n in names)
    )
    return {name: r.text for name, r in zip(names, responses, strict=True)}


def _local_texts(folder: Path) -> dict[str, str]:
    files = [p for p in folder.glob("*") if p.is_file() and _wanted(p.name)] if folder.is_dir() else []
    return {p.name: p.read_text("utf-8") for p in files}


async def _own_texts(settings: Settings, ref: ProjectRef) -> dict[str, str]:
    path = project_path(ref)
    if path is not None:
        return await asyncio.to_thread(_local_texts, path / WORKFLOWS_FOLDER)
    app = github_app.shared_app(settings)
    async with app.api_client((await app.installation_token(ref.home)).token) as client:
        return await _remote_texts(client, ref.home, WORKFLOWS_FOLDER)


async def _base_token(app: GitHubApp, home: str, base: str) -> str:
    """
    Return a token reading `base` for the project of `home`: never another account's private repository.

    Through the home's own account's installation when it reaches the base, else the home's token, which reads only the
    public repositories beside the home.
    """
    try:
        own, other = await app.installation(home), await app.installation(base)
    except GitHubNotFoundError:
        return (await app.installation_token(home)).token
    if own.id != other.id:
        return (await app.installation_token(home)).token
    return (await app.repositories_token([base], PERMISSIONS["read"])).token


async def _repository_texts(settings: Settings, ref: ProjectRef, extends: ExtendsConfig) -> dict[str, str]:
    app = github_app.shared_app(settings)
    async with app.api_client(await _base_token(app, ref.home, extends.repo)) as client:
        try:  # the folder itself first: a base with no workflows is fine, one fact cannot read is not
            await client.get(f"/repos/{extends.repo}/contents/{extends.path}", params={"ref": extends.ref})
        except GitHubNotFoundError as exc:
            msg = (
                f"the base {extends.repo} has no {extends.path}/ folder at {extends.ref}, or fact cannot read it: a "
                f"private one needs the GitHub App installed on it, in the account of {ref.home}"
            )
            raise HomeError(msg) from exc
        return await _remote_texts(client, extends.repo, f"{extends.path}/{WORKFLOWS_DIR}", extends.ref)


async def _base_texts(settings: Settings, ref: ProjectRef, extends: Extends) -> tuple[WorkflowBase, dict[str, str]]:
    if extends == STOCK:
        sha = await asyncio.to_thread(factory_sha)
        base = WorkflowBase(name=STOCK, repo=settings.upgrade.repository, ref="HEAD" if sha == UNKNOWN else sha)
        return base, await asyncio.to_thread(_local_texts, REPO_ROOT / WORKFLOWS_FOLDER)
    assert isinstance(extends, ExtendsConfig)  # noqa: S101 - the only other form
    base = WorkflowBase(name=extends.repo, repo=extends.repo, ref=extends.ref)
    return base, await _repository_texts(settings, ref, extends)


async def _extends(settings: Settings, ref: ProjectRef) -> Extends | None:
    try:
        return (await project_settings(settings, ref)).extends
    except HomeConfigError:
        return None  # its `project.yaml` is missing or invalid, which the project's settings say: its own files alone


def _split(texts: Mapping[str, str], suffix: str) -> dict[str, str]:
    return {n.removesuffix(suffix): t for n, t in sorted(texts.items()) if n.endswith(suffix)}


async def workflow_files(settings: Settings, ref: ProjectRef, config: ProjectConfig | None = None) -> WorkflowFiles:
    """Read the project's workflow files over its base's; `config`: its `.fact/project.yaml` when already read."""
    path = project_path(ref)
    where = str(path or ref.home)
    try:
        extends = config.extends if config is not None else await _extends(settings, ref)
        own = await _own_texts(settings, ref)
        base, given = (None, {}) if extends is None else await _base_texts(settings, ref, extends)
    except GitHubAppConfigError as exc:
        msg = f"the GitHub App is not configured: {exc}"
        raise HomeError(msg) from exc
    except (GitHubError, httpx.HTTPError, OSError) as exc:
        msg = f"cannot read the workflow files of {where}: {reason_of(exc)}"
        raise HomeError(msg) from exc
    texts = {**given, **own}  # a project file replaces the base's of the same name whole
    return WorkflowFiles(
        where=where,
        configs=_split(texts, WORKFLOW_SUFFIX),
        sources=_split(texts, SOURCE_SUFFIX),
        base=base,
        base_folder=extends.path if isinstance(extends, ExtendsConfig) else FACT_DIR,
        from_base=frozenset(given.keys() - own.keys()),
    )


def parse_workflows(files: WorkflowFiles, *, skip_invalid: bool = False) -> dict[str, WorkflowConfig]:
    """Parse each workflow's settings file, by workflow name; `HomeError` names an invalid one, unless skipped."""
    found: dict[str, WorkflowConfig] = {}
    for name, text in files.configs.items():
        file = f"{name}{WORKFLOW_SUFFIX}"
        base = files.base_of(file)
        where = files.where if base is None else f"base {base.name}"
        try:
            found[name] = parse_config(text, f"{where}:{files.path_of(file)}", WorkflowConfig)
        except ConfigError as exc:
            if not skip_invalid:
                raise HomeError(str(exc)) from exc
            log.info("workflow_file_skipped", workflow=name, error=str(exc))
    return found


async def project_workflows(
    settings: Settings, ref: ProjectRef, config: ProjectConfig, *, skip_invalid: bool = False
) -> dict[str, WorkflowConfig]:
    """Read each workflow's settings, by workflow name, its base's included (`workflow_files`)."""
    return parse_workflows(await workflow_files(settings, ref, config), skip_invalid=skip_invalid)
