"""
`classify_signals`: the deterministic half of classify. Raises review signals from the change set, with no LLM.

- `schema_change`, `api_change`, `always_review`, `review_before_merge`: a changed path matches a glob of the input's,
  the `ChangeSet` step's `classify` rules.
- `api_breaking`: a JSON file under `api_paths` (such as the OpenAPI snapshot) lost or changed anything; additions alone
  are only `api_change`.
- `task_closed`: the task's source says the task was closed while the run went on.

The globs come with the input, from the workflow code the run runs (its version's, never the run's branch), and the
task source from the project's registered checkout, so a change cannot loosen the rules it is judged by. The changed
paths are each PR's files as GitHub lists them (a rename as its two paths), and an API file is read from GitHub at the
PR's head and at its merge base with the base branch: this is the control zone, and nothing is read from the run's
workspace, where the agent controls git itself (`docs/spec/14-dogfooding-and-safety.md`, Security strategy).
"""

import asyncio
import json
from collections.abc import Mapping
from pathlib import Path, PurePosixPath
from typing import Any
from urllib.parse import quote

import httpx
from fact.core.activity_contract import CLASSIFY_SIGNALS
from fact.core.change_set_inputs import ClassifySignalsInput
from fact.core.classification import ChangedPath, ClassifySignal, SignalName
from fact.core.config_files import ConfigError
from fact.core.factory_project import is_factory
from fact.core.github import GitHubAccess, GitHubAppConfigError, GitHubError, GitHubNotFoundError
from fact.core.logging import bind_run, get_logger
from fact.core.project_config import ProjectConfig, load_project_config
from fact.core.settings import Settings, get_settings, project_path
from fact.core.tasks import source_for
from fact.core.types import PRRef
from fact.worker.pull_requests import PRFilesError, pr_files
from fact.worker.registry import Registry, StaticRegistry
from temporalio import activity
from temporalio.exceptions import ApplicationError

log = get_logger(__name__)

RAW = "application/vnd.github.raw+json"  # a file's content as is, any size
PERMANENT_STATUSES = frozenset({401, 404, 422})  # bad credentials, PR or App not found, bad request
NO_APP = "GitHub App not configured: set FACT_GITHUB_APP_ID and FACT_GITHUB_APP_PRIVATE_KEY_PATH"

PATH_SIGNALS: tuple[tuple[SignalName, str], ...] = (
    ("schema_change", "schema_paths"),
    ("api_change", "api_paths"),
    ("always_review", "always_review_paths"),
    ("review_before_merge", "review_before_merge_paths"),
)


def _non_retryable(message: str) -> ApplicationError:
    return ApplicationError(message, non_retryable=True)


def matches(path: str, globs: list[str]) -> bool:
    """Whether a repository-relative path matches any glob; `**` spans folders, `*` stays within one."""
    pure = PurePosixPath(path)
    return any(pure.full_match(glob) for glob in globs)


def removes_or_changes(old: Any, new: Any) -> bool:  # noqa: ANN401 - any JSON value
    """
    Whether `new` lost or changed anything `old` had; additions alone are not.

    Objects keep every key; arrays keep every element (in any order, so an edited element counts as removed);
    scalars stay equal.
    """
    if isinstance(old, dict):
        return not isinstance(new, dict) or any(k not in new or removes_or_changes(v, new[k]) for k, v in old.items())
    if isinstance(old, list):
        return not isinstance(new, list) or any(item not in new for item in old)
    return old != new


async def _merge_base(client: httpx.AsyncClient, pr: PRRef) -> str:
    """Return the commit the PR's files are listed against: the merge base of its head with its base branch."""
    current = (await client.get(f"/repos/{pr.repo}/pulls/{pr.number}")).json()
    base = quote(str((current.get("base") or {}).get("ref", "")), safe="")
    compare = (await client.get(f"/repos/{pr.repo}/compare/{base}...{pr.head_sha}")).json()
    return str(compare["merge_base_commit"]["sha"])


async def _json_at(client: httpx.AsyncClient, repo: str, rev: str, path: str) -> Any:  # noqa: ANN401 - any JSON value
    """Read the JSON file at `rev:path` from GitHub; None when it is missing or is not JSON."""
    try:
        response = await client.get(
            f"/repos/{repo}/contents/{quote(path)}", params={"ref": rev}, headers={"Accept": RAW}
        )
    except GitHubNotFoundError:
        return None
    try:
        return json.loads(response.text)
    except ValueError:
        return None


async def _api_breaking(client: httpx.AsyncClient, pr: PRRef, base: str, path: str) -> bool:
    old = await _json_at(client, pr.repo, base, path)
    if old is None:  # new file, or not JSON: nothing published to break
        return False
    return removes_or_changes(old, await _json_at(client, pr.repo, pr.head_sha, path))


async def _pr_signals(
    client: httpx.AsyncClient, spec: ClassifySignalsInput, pr: PRRef
) -> dict[SignalName, list[ChangedPath]]:
    """Return the signals of one PR's files, as GitHub lists them."""
    try:
        files = await pr_files(client, pr.repo, pr.number)
    except PRFilesError as exc:
        raise _non_retryable(str(exc)) from exc
    found: dict[SignalName, list[ChangedPath]] = {}
    base: str | None = None
    for path in [path for f in files for path in f.paths]:
        changed = ChangedPath(repo=pr.repo, path=path)
        for name, field in PATH_SIGNALS:
            if matches(path, getattr(spec, field)):
                found.setdefault(name, []).append(changed)
        if matches(path, spec.api_paths):
            base = base or await _merge_base(client, pr)
            if await _api_breaking(client, pr, base, path):
                found.setdefault("api_breaking", []).append(changed)
    return found


class ClassifyActivities:
    def __init__(
        self,
        github: GitHubAccess | None,
        settings: Settings | None = None,
        registry: Registry | None = None,
        checkouts: Mapping[str, Path] | None = None,
    ) -> None:
        self._github = github
        self._settings = settings
        self._registry = registry or StaticRegistry()
        self._checkouts = dict(checkouts or {})  # project -> the checkout of the version this worker serves

    async def _project(self, name: str) -> ProjectConfig:
        ref = await self._registry.get(name)
        path = (project_path(ref) if ref else None) or self._checkouts.get(name)
        if path is None:
            msg = f"project {name!r} has no checkout to read its repositories and task source from"
            raise _non_retryable(msg)
        try:
            return await asyncio.to_thread(load_project_config, path, factory=is_factory(name))
        except ConfigError as exc:
            raise _non_retryable(str(exc)) from exc

    async def _task_closed(self, config: ProjectConfig, key: str) -> bool:
        try:
            source = source_for(config, self._settings or get_settings(), app=self._github)
        except GitHubAppConfigError as exc:
            log.warning("task_source_unavailable", task_key=key, error=str(exc))
            return False
        return source is not None and await source.is_closed(key)

    @activity.defn(name=CLASSIFY_SIGNALS)
    async def classify_signals(self, spec: ClassifySignalsInput) -> list[ClassifySignal]:
        with bind_run(spec.run_id):
            config = await self._project(spec.project)
            found: dict[SignalName, list[ChangedPath]] = {}
            for name, paths in (await self._signals(spec)).items():
                found.setdefault(name, []).extend(paths)
            if await self._task_closed(config, spec.task_key):
                found["task_closed"] = []
            signals = [ClassifySignal(name=name, paths=paths) for name, paths in found.items()]
            log.info("classify_signals", signals={s.name: [p.path for p in s.paths] for s in signals})
            return signals

    async def _signals(self, spec: ClassifySignalsInput) -> dict[SignalName, list[ChangedPath]]:
        """Return the path and API signals of every PR of the change set, read from GitHub."""
        if self._github is None:
            raise _non_retryable(NO_APP)
        found: dict[SignalName, list[ChangedPath]] = {}
        try:
            for pr in spec.prs:
                token = await self._github.installation_token(pr.repo)
                async with self._github.api_client(token.token) as client:
                    for name, paths in (await _pr_signals(client, spec, pr)).items():
                        found.setdefault(name, []).extend(paths)
        except GitHubError as exc:
            if exc.status_code in PERMANENT_STATUSES:
                raise _non_retryable(str(exc)) from exc
            raise
        return found
