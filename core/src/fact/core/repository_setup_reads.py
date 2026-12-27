"""
What the repository setup checklist reads of GitHub (`fact.core.repository_setup`), with the App's own permissions.

Only GETs on the repository, after minting (or reusing) its installation token: nothing here writes a setting, and a
read the App cannot make is kept as its error, which the check turns into `unknown`. `repository_setup` reads each
repository of a project at once and returns their checklists, the order given (the home first).
"""

import asyncio
import base64
from collections.abc import Sequence
from dataclasses import replace

import httpx
from fact.core.github.app import GitHubApp
from fact.core.github.app_models import split_full_name
from fact.core.github.client import GitHubError, GitHubNotFoundError
from fact.core.github.labels import existing_labels
from fact.core.github.pages import GitHubListTooLongError, pages
from fact.core.repository_setup import checklist
from fact.core.repository_setup_models import MergePolicy, Read, RepositoryReads, RepositorySetup

WORKFLOWS_DIR = ".github/workflows"
WORKFLOW_SUFFIXES = (".yml", ".yaml")


def _failed(exc: BaseException) -> Read:
    return Read(error=str(exc) or type(exc).__name__, missing=isinstance(exc, GitHubNotFoundError))


async def _get(client: httpx.AsyncClient, path: str, params: dict[str, str] | None = None) -> Read:
    try:
        return Read(value=(await client.get(path, params=params)).json())
    except (GitHubError, httpx.HTTPError) as exc:
        return _failed(exc)


async def _labels(client: httpx.AsyncClient, owner: str, repo: str) -> Read:
    try:
        return Read(value=await existing_labels(client, owner, repo))
    except (GitHubError, GitHubListTooLongError, httpx.HTTPError) as exc:
        return _failed(exc)


async def _rules(client: httpx.AsyncClient, path: str) -> Read:
    try:
        return Read(value=await pages(client, path))
    except (GitHubError, GitHubListTooLongError, httpx.HTTPError) as exc:
        return _failed(exc)


async def _workflows(client: httpx.AsyncClient, owner: str, repo: str, branch: str) -> Read:
    """Every CI workflow file on the default branch, as text; `missing` when the repository has none."""
    try:
        listing = (await client.get(f"/repos/{owner}/{repo}/contents/{WORKFLOWS_DIR}", params={"ref": branch})).json()
        texts: list[str] = []
        for entry in listing if isinstance(listing, list) else []:
            if entry.get("type") != "file" or not str(entry.get("name", "")).endswith(WORKFLOW_SUFFIXES):
                continue
            path = f"/repos/{owner}/{repo}/contents/{WORKFLOWS_DIR}/{entry['name']}"
            found = (await client.get(path, params={"ref": branch})).json()
            texts.append(base64.b64decode(found.get("content") or "").decode("utf-8", errors="replace"))
    except (GitHubError, httpx.HTTPError) as exc:
        return _failed(exc)
    if not texts:
        return Read(missing=True, error=f"no workflow file in {WORKFLOWS_DIR}")
    return Read(value=texts)


async def _skipped() -> Read:
    return Read()


async def _branch_reads(client: httpx.AsyncClient, base: RepositoryReads, repo: Read) -> RepositoryReads:
    owner, name = split_full_name(base.full_name)
    if repo.error:  # without the repository, its default branch is not known: every read after it fails the same way
        return replace(base, repo=repo, labels=repo, workflows=repo, rules=repo, branch=repo)
    branch = str((repo.value or {}).get("default_branch") or "main")
    labels, workflows, rules, protection = await asyncio.gather(
        _labels(client, owner, name) if base.task_repository else _skipped(),
        _workflows(client, owner, name, branch) if base.home else _skipped(),
        _rules(client, f"/repos/{owner}/{name}/rules/branches/{branch}"),
        _get(client, f"/repos/{owner}/{name}/branches/{branch}"),
    )
    return replace(base, repo=repo, labels=labels, workflows=workflows, rules=rules, branch=protection)


async def _app_slug(app: GitHubApp) -> str | None:
    """Return the App's slug for its install link, or None when GitHub does not answer (the link stays as it was)."""
    try:
        return (await app.app_info()).slug
    except GitHubError, httpx.HTTPError, KeyError:
        return None


async def read_repository(app: GitHubApp, full_name: str, *, home: bool, task_repository: bool) -> RepositoryReads:
    """Read what the checklist needs of one repository; a read the App cannot make carries its error."""
    base = RepositoryReads(full_name=full_name, home=home, task_repository=task_repository)
    try:
        token = await app.installation_token(full_name)
    except (GitHubError, httpx.HTTPError, ValueError) as exc:
        failed = _failed(exc)
        unread = Read(error=f"the App has no token for {full_name}: {failed.error}")
        fields = dict.fromkeys(("repo", "labels", "workflows", "rules", "branch"), unread)
        slug = await _app_slug(app) if failed.missing else None
        return replace(base, permissions=failed, app_slug=slug, **fields)
    base = replace(base, permissions=Read(value=dict(token.permissions)))
    owner, name = split_full_name(full_name)
    async with app.api_client(token.token) as client:
        repo = await _get(client, f"/repos/{owner}/{name}")
        return await _branch_reads(client, base, repo)


def unreadable(full_name: str, reason: str, *, home: bool, task_repository: bool) -> RepositoryReads:
    """Return the reads of a repository the App cannot read at all (not configured, say): every check is `unknown`."""
    unread = Read(error=reason)
    fields = dict.fromkeys(("permissions", "repo", "labels", "workflows", "rules", "branch"), unread)
    base = RepositoryReads(full_name=full_name, home=home, task_repository=task_repository)
    return replace(base, **fields)


async def repository_setup(
    app: GitHubApp | str,
    repositories: Sequence[str],
    *,
    home: str,
    task_repository: str | None,
    policy: MergePolicy,
) -> list[RepositorySetup]:
    """
    Each repository's checklist, in the order given, the task repository added last when it is not one of them.

    `app` is the App, or why it cannot be used (not configured): then every check is `unknown`, saying so.
    """
    names = list(dict.fromkeys([*repositories, *([task_repository] if task_repository else [])]))

    def flags(name: str) -> dict[str, bool]:
        is_task = task_repository is not None and name.lower() == task_repository.lower()
        return {"home": name.lower() == home.lower(), "task_repository": is_task}

    if isinstance(app, str):
        reads = [unreadable(n, app, **flags(n)) for n in names]
    else:
        reads = list(await asyncio.gather(*(read_repository(app, n, **flags(n)) for n in names)))
    return [checklist(r, policy) for r in reads]
