"""
Read a project's schedule files, `.fact/schedules/<name>.yaml` (`fact.core.schedule_config`).

They are read as `project_settings` reads its `.fact/project.yaml`: from its registered checkout, else its home's
default branch on GitHub through the App the caller passes; without one, a project without a checkout has none.

The folder is read whole: one listing, then every file. A file that does not parse is returned with its error, so the
caller can leave that task as it was rather than drop it; a folder that cannot be read raises `HomeError`.

`read_prompt` reads a `prompt` schedule's body, `.fact/prompts/<prompt>.md`, the same way, when a run of it starts.
"""

import asyncio
from dataclasses import dataclass
from pathlib import Path

import httpx
from fact.api.github_errors import reason_of
from fact.api.project_home import RAW, HomeError
from fact.core.config_files import ConfigError, parse_config
from fact.core.github import GitHubApp, GitHubAppConfigError, GitHubError, GitHubNotFoundError
from fact.core.project_config import FACT_DIR
from fact.core.schedule_config import SCHEDULE_SUFFIX, SCHEDULES_DIR, ScheduleConfig
from fact.core.settings import project_path
from fact.core.settings_sections import ProjectRef

SCHEDULES_FOLDER = f"{FACT_DIR}/{SCHEDULES_DIR}"
PROMPTS_FOLDER = f"{FACT_DIR}/prompts"


@dataclass(frozen=True)
class ScheduleFile:
    """One schedule file: its task name (the file's stem), its path in the home and its config, or why it is invalid."""

    name: str
    path: str  # `.fact/schedules/<name>.yaml`
    config: ScheduleConfig | None
    error: str = ""


def _parse(where: str, texts: dict[str, str]) -> list[ScheduleFile]:
    files = []
    for file_name, text in sorted(texts.items()):
        path = f"{SCHEDULES_FOLDER}/{file_name}"
        name = file_name.removesuffix(SCHEDULE_SUFFIX)
        try:
            files.append(ScheduleFile(name, path, parse_config(text, f"{where}:{path}", ScheduleConfig)))
        except ConfigError as exc:
            files.append(ScheduleFile(name, path, None, str(exc)))
    return files


def _local_texts(home_path: Path) -> dict[str, str]:
    folder = home_path / SCHEDULES_FOLDER
    if not folder.is_dir():
        return {}
    return {p.name: p.read_text("utf-8") for p in folder.glob(f"*{SCHEDULE_SUFFIX}") if p.is_file()}


async def _home_texts(app: GitHubApp, home: str) -> dict[str, str]:
    """List `.fact/schedules/` on the home's default branch once, then read its files in parallel."""
    token = await app.installation_token(home)
    async with app.api_client(token.token) as client:
        try:
            listing = (await client.get(f"/repos/{home}/contents/{SCHEDULES_FOLDER}")).json()
        except GitHubNotFoundError:
            return {}
        names = [item["name"] for item in listing if item["type"] == "file" and item["name"].endswith(SCHEDULE_SUFFIX)]
        responses = await asyncio.gather(
            *(client.get(f"/repos/{home}/contents/{SCHEDULES_FOLDER}/{n}", headers={"Accept": RAW}) for n in names)
        )
    return {name: r.text for name, r in zip(names, responses, strict=True)}


async def read_schedules(ref: ProjectRef, app: GitHubApp | None) -> list[ScheduleFile]:
    """Read every schedule file of the project: from its local checkout, else through `app` its home's default branch."""
    path = project_path(ref)
    try:
        if path is not None:
            return _parse(str(path), await asyncio.to_thread(_local_texts, path))
        if app is None:
            msg = "no local checkout and no GitHub App to read the project's home with"
            raise HomeError(msg)
        return _parse(ref.home, await _home_texts(app, ref.home))
    except GitHubAppConfigError as exc:
        msg = f"the GitHub App is not configured: {exc}"
        raise HomeError(msg) from exc
    except (GitHubError, httpx.HTTPError, OSError) as exc:
        msg = f"cannot read the schedule files of {path or ref.home}: {reason_of(exc)}"
        raise HomeError(msg) from exc


async def _home_prompt(app: GitHubApp, home: str, path: str) -> str:
    token = await app.installation_token(home)
    async with app.api_client(token.token) as client:
        return (await client.get(f"/repos/{home}/contents/{path}", headers={"Accept": RAW})).text


async def read_prompt(ref: ProjectRef, app: GitHubApp | None, name: str) -> str:
    """Read `.fact/prompts/<name>.md` of the project: from its local checkout, else through `app` its home's."""
    rel = f"{PROMPTS_FOLDER}/{name}.md"
    path = project_path(ref)
    try:
        if path is not None:
            return await asyncio.to_thread((path / rel).read_text, "utf-8")
        if app is None:
            msg = "no local checkout and no GitHub App to read the project's home with"
            raise HomeError(msg)
        return await _home_prompt(app, ref.home, rel)
    except GitHubAppConfigError as exc:
        msg = f"the GitHub App is not configured: {exc}"
        raise HomeError(msg) from exc
    except (GitHubError, httpx.HTTPError, OSError) as exc:
        msg = f"cannot read {rel} of {path or ref.home}: {reason_of(exc)}"
        raise HomeError(msg) from exc
