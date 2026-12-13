"""A bare repository standing in for a project's home on GitHub, for the loader's tests."""

import subprocess
import uuid
from pathlib import Path

from fact.worker.host_git import LONG_PATHS

HOME = "acme/home"
HELLO = '''
from fact.sdk import Workflow, workflow


class Helper:
    """Not a workflow: ignored."""


class Base(Workflow):
    """A Workflow subclass without @workflow: ignored."""


@workflow("hello")
class Hello(Base):
    async def steps(self) -> None:
        return None
'''
ROUTE_FILE = ".fact/hooks/route.py"
# the `route` hook of a home: any workflow its version defines
ROUTE = """
from fact.sdk import TaskInfo, Workflow, route

from .. import workflows


@route
def route(task: TaskInfo) -> type[Workflow]:
    for module in list(vars(workflows).values()):
        for value in list(getattr(module, "__dict__", {}).values()):
            if isinstance(value, type) and "__temporal_workflow_definition" in vars(value):
                return value
    raise LookupError(task.key)
"""


def with_route(files: dict[str, str]) -> dict[str, str]:
    """Add the `route` hook to files that write `.fact/`, unless they hold one."""
    if any(rel.startswith(".fact/") for rel in files):
        return {ROUTE_FILE: ROUTE, **files}
    return files


def _git(*args: str, cwd: Path) -> str:
    # `core.longpaths` as the loader's own git: a pinned clone's pack files pass Windows' 260 characters under tmp_path.
    command = ["git", *LONG_PATHS, *args]
    result = subprocess.run(command, cwd=cwd, capture_output=True, text=True, check=True)  # noqa: S603
    return result.stdout.strip()


class HomeRepo:
    """A bare repository standing in for the project's home on GitHub, with a clone to push commits from."""

    def __init__(self, root: Path) -> None:
        self.bare = root / "home.git"
        self.seed = root / "seed"
        _git("init", "--bare", "-b", "main", str(self.bare), cwd=root)
        _git("clone", str(self.bare), str(self.seed), cwd=root)
        _git("config", "user.name", "seed", cwd=self.seed)
        _git("config", "user.email", "seed@example.com", cwd=self.seed)

    def push(self, files: dict[str, str]) -> str:
        """Commit and push `files` (with the `route` hook, `with_route`); the new head."""
        for rel, text in with_route(files).items():
            path = self.seed / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
        _git("add", ".", cwd=self.seed)
        _git("commit", "-m", "update", cwd=self.seed)
        _git("push", "origin", "HEAD:main", cwd=self.seed)
        return _git("rev-parse", "HEAD", cwd=self.seed)


def _project() -> str:
    """Return a fresh project name per test, so module names never collide across tests in one process."""
    return f"acme-{uuid.uuid4().hex[:8]}"
