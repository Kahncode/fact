"""
Which of the paths a merge changed are inputs of the repository's `setup`, so the run sets the workspace up again.

A run sets its workspace up before it merges the base into a resumed branch (`fact.sdk.run.Run.workspace`); the merge
needs a second setup only when it changed what setup reads: the dependency manifests and lockfiles (by file name, at
any depth: `web/package.json` as well as `package.json`), `.fact/repo.yaml` (the setup commands themselves), and each
file a setup command names (`scripts/setup.py` in `[uv, run, python, scripts/setup.py]`).
"""

from collections.abc import Iterable
from pathlib import PurePosixPath

from fact.core.project_config import FACT_DIR, REPO_FILE, Command

# the files package managers and git hook installers read to install an environment
MANIFESTS = frozenset(
    {
        "pyproject.toml",
        "uv.lock",
        "poetry.lock",
        "Pipfile",
        "Pipfile.lock",
        "setup.py",
        "setup.cfg",
        ".python-version",
        "package.json",
        "pnpm-lock.yaml",
        "pnpm-workspace.yaml",
        "package-lock.json",
        "yarn.lock",
        ".npmrc",
        ".nvmrc",
        ".node-version",
        ".tool-versions",
        "Cargo.toml",
        "Cargo.lock",
        "go.mod",
        "go.sum",
        "Gemfile",
        "Gemfile.lock",
        ".pre-commit-config.yaml",
    }
)
REQUIREMENTS_PREFIX = "requirements"  # requirements.txt, requirements-dev.txt, ...


def _normal(path: str) -> str:
    return PurePosixPath(path.replace("\\", "/")).as_posix().removeprefix("./")


def setup_inputs(changed: Iterable[str], setup: Iterable[Command] = ()) -> list[str]:
    """Return the paths of `changed` (relative to the clone) that `setup`, the repository's commands, reads."""
    named = {_normal(arg) for argv in setup for arg in argv[1:]}
    found: list[str] = []
    for path in changed:
        normal = _normal(path)
        name = PurePosixPath(normal).name
        if (
            name in MANIFESTS
            or (name.startswith(REQUIREMENTS_PREFIX) and name.endswith(".txt"))
            or normal == f"{FACT_DIR}/{REPO_FILE}"
            or normal in named
        ):
            found.append(path)
    return found
