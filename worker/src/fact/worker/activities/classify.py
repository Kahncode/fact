"""
`classify_signals`: the deterministic half of classify. Raises review signals from the change set, with no LLM.

- `schema_change`, `api_change`, `always_review`: a changed path matches a glob of the input's, the `ChangeSet` step's
  `classify` rules.
- `api_breaking`: a JSON file under `api_paths` (such as the OpenAPI snapshot) lost or changed anything; additions alone
  are only `api_change`.
- `task_closed`: the task's source says the task was closed while the run went on.

The globs come with the input, from the workflow code the run runs (its version's, never the run's branch), and the
task source and default branches from the project's registered checkout, so a change cannot loosen the rules it is
judged by. Each repository's diff is its branch against the merge base with its default branch,
read with git through `Runner.exec` (the `workspace` zone: in the run's container with the `docker` pool).
"""

import asyncio
import json
from collections.abc import Mapping
from pathlib import Path, PurePosixPath
from typing import Any

from fact.core.activity_contract import CLASSIFY_SIGNALS, ClassifySignalsInput
from fact.core.classification import ChangedPath, ClassifySignal, SignalName
from fact.core.factory_project import is_factory
from fact.core.github import GitHubAppConfigError
from fact.core.logging import bind_run, get_logger
from fact.core.project_config import ConfigError, ProjectConfig, load_project_config
from fact.core.settings import Settings, get_settings, project_path
from fact.core.tasks import source_for
from fact.worker.registry import Registry, StaticRegistry
from fact.worker.runners.base import Runner
from fact.worker.workspace_git import WorkspaceGit
from temporalio import activity
from temporalio.exceptions import ApplicationError

log = get_logger(__name__)

PATH_SIGNALS: tuple[tuple[SignalName, str], ...] = (
    ("schema_change", "schema_paths"),
    ("api_change", "api_paths"),
    ("always_review", "always_review_paths"),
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


async def _git(git: WorkspaceGit, *args: str) -> tuple[int, list[str]]:
    return await git("-c", "core.quotePath=false", *args)


async def _changed(git: WorkspaceGit, default_branch: str) -> tuple[str, list[str]]:
    """Return the merge base with `origin/<default_branch>` and the paths changed since it, up to HEAD."""
    code, lines = await _git(git, "merge-base", "HEAD", f"origin/{default_branch}")
    if code != 0 or not lines:
        msg = f"no merge base with origin/{default_branch} in {git.worktree}: {' '.join(lines)}"
        raise _non_retryable(msg)
    base = lines[0].strip()
    code, lines = await _git(git, "diff", "--name-only", "--no-renames", base, "HEAD")
    if code != 0:
        msg = f"git diff failed in {git.worktree} ({code}): {' '.join(lines)}"
        raise _non_retryable(msg)
    return base, [line.strip() for line in lines if line.strip()]


async def _json_at(git: WorkspaceGit, rev: str, path: str) -> Any:  # noqa: ANN401 - any JSON value
    """Read the JSON file at `rev:path`; None when it is missing or is not JSON."""
    code, lines = await _git(git, "show", f"{rev}:{path}")
    if code != 0:
        return None
    try:
        return json.loads("\n".join(lines))
    except ValueError:
        return None


async def _api_breaking(git: WorkspaceGit, base: str, path: str) -> bool:
    old = await _json_at(git, base, path)
    if old is None:  # new file, or not JSON: nothing published to break
        return False
    return removes_or_changes(old, await _json_at(git, "HEAD", path))


async def _repo_signals(
    config: ProjectConfig, spec: ClassifySignalsInput, repo: str, git: WorkspaceGit
) -> dict[SignalName, list[ChangedPath]]:
    default_branch = next((r.default_branch for r in config.repositories if r.full_name == repo), "main")
    base, paths = await _changed(git, default_branch)
    found: dict[SignalName, list[ChangedPath]] = {}
    for path in paths:
        changed = ChangedPath(repo=repo, path=path)
        for name, field in PATH_SIGNALS:
            if matches(path, getattr(spec, field)):
                found.setdefault(name, []).append(changed)
        if matches(path, spec.api_paths) and await _api_breaking(git, base, path):
            found.setdefault("api_breaking", []).append(changed)
    return found


class ClassifyActivities:
    def __init__(
        self,
        runner: Runner,
        settings: Settings | None = None,
        registry: Registry | None = None,
        checkouts: Mapping[str, Path] | None = None,
    ) -> None:
        self._runner = runner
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
            source = source_for(config, self._settings or get_settings())
        except GitHubAppConfigError as exc:
            log.warning("task_source_unavailable", task_key=key, error=str(exc))
            return False
        return source is not None and await source.is_closed(key)

    @activity.defn(name=CLASSIFY_SIGNALS)
    async def classify_signals(self, spec: ClassifySignalsInput) -> list[ClassifySignal]:
        with bind_run(spec.run_id):
            config = await self._project(spec.project)
            found: dict[SignalName, list[ChangedPath]] = {}
            for repo, worktree in spec.handle.repos.items():
                git = WorkspaceGit(self._runner, spec.handle, worktree)
                for name, paths in (await _repo_signals(config, spec, repo, git)).items():
                    found.setdefault(name, []).extend(paths)
            if await self._task_closed(config, spec.task_key):
                found["task_closed"] = []
            signals = [ClassifySignal(name=name, paths=paths) for name, paths in found.items()]
            log.info("classify_signals", signals={s.name: [p.path for p in s.paths] for s in signals})
            return signals
