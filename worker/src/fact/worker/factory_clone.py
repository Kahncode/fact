"""Whether a clone of the workspace is fact's own repository: its `.fact/project.yaml` gives it the role `factory`."""

from fact.core.fact_check import FACTORY_ROLE
from fact.core.project_config import FACT_DIR, PROJECT_FILE, ConfigError, parse_project_repositories
from fact.core.types import WorkspaceHandle
from fact.worker.runners import Runner, RunnerError
from fact.worker.workspace_read import read_text


async def is_factory_clone(runner: Runner, handle: WorkspaceHandle, repo: str, worktree: str) -> bool:
    """
    Whether clone `repo` (full name) at `worktree` is fact's own repository; False when its project.yaml is unreadable.

    Only `repositories` is read: a branch that changes another key of its project.yaml stays fact's.
    """
    relative = f"{FACT_DIR}/{PROJECT_FILE}"
    try:
        text = await read_text(runner, handle, worktree, relative)
        repos = [] if text is None else parse_project_repositories(text, f"{repo}:{relative}")
    except ConfigError, RunnerError, UnicodeDecodeError:
        return False  # whoever needs the file reports a project.yaml it cannot read
    return any(r.full_name == repo and r.role == FACTORY_ROLE for r in repos)
