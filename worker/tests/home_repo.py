"""A bare repository standing in for a project's home on GitHub, for the loader's tests."""

import subprocess
import uuid
from pathlib import Path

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


def _git(*args: str, cwd: Path) -> str:
    result = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=True)  # noqa: S603, S607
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
        for rel, text in files.items():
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
