"""
Whether a clone of the workspace is fact's own repository, and whether its own code can run.

Its `.fact/project.yaml` gives fact's own the role `factory`; a clone in the middle of a merge with conflicts cannot run
its own code (`has_unmerged_paths`).
"""

from fact.core.config_files import ConfigError
from fact.core.fact_check import FACTORY_ROLE
from fact.core.project_config import FACT_DIR, PROJECT_FILE, parse_project_repositories
from fact.core.types import WorkspaceHandle
from fact.worker.runners import Runner, RunnerError
from fact.worker.workspace_git import WorkspaceGit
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


async def has_unmerged_paths(runner: Runner, handle: WorkspaceHandle, worktree: str) -> bool:
    """
    Whether the clone at `worktree` holds unmerged paths (a merge stopped on conflicts); True when git cannot say.

    Its files then carry conflict markers, so code run from the clone itself (the harness in fact's own repository)
    may not even import, and the session that would resolve them could never start.
    """
    code, lines = await WorkspaceGit(runner, handle, worktree)("ls-files", "--unmerged")
    return code != 0 or any(line.strip() for line in lines)
