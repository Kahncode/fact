"""
Why a project version could not be loaded, classified where each failure is raised (`fact.core.refusals`).

`WorkflowLoadError` carries the refusal's class (`project`, `access`, `factory`, `machine`), its cause and subject
(what keys a factory problem), and the file and line when known; `Refused` is what the worker keeps and notifies of a
refused version. `project` and `factory` refusals are settled by a commit (`settled`): notified at once and not tried
again before the home's next commit. `access` is notified at once too. Only `machine` failures are retried each
round (`fact.worker.config_versions`).
"""

import re
from dataclasses import dataclass
from pathlib import Path

from fact.core.refusals import SETTLED_CLASSES, RefusalClass

# what git prints when GitHub refuses the credential, or the repository is out of its reach (GitHub answers "not
# found" for a private repository it does not show)
_ACCESS = re.compile(
    r"authentication failed|permission denied|repository not found|could not read username|"
    r"invalid username or password|access denied|the requested url returned error: 40[13]|"
    r"write access to repository not granted",
    re.IGNORECASE,
)
DOCKER = "docker"  # the cause of a `machine` refusal for Docker unavailable
GIT = "git"  # git or the network: a clone, a fetch, `ls-remote`
FILESYSTEM = "filesystem"  # a disk or file-system error
LOAD = "load"  # any other failure of the machine
BASE = "base"  # the cause when the version's base (`extends`, `fact.worker.bases`) is what fails
SECRET = "secret"  # a secret a harness references is not in the runner's environment  # noqa: S105  # pragma: allowlist secret


class WorkflowLoadError(Exception):
    """A project's workflows could not be checked out or imported; the message names the project or file."""

    default_class = RefusalClass.MACHINE

    def __init__(  # noqa: PLR0913 - what a refusal says, each optional
        self,
        message: str,
        *,
        home_sha: str | None = None,
        sandbox: str | None = None,
        refusal_class: RefusalClass | None = None,
        cause: str = "",
        subject: str = "",
        file: str | None = None,
        line: int | None = None,
    ) -> None:
        super().__init__(message)
        self.home_sha = home_sha  # the version refused, once known
        self.sandbox = sandbox  # the sandbox whose folder or build failed, if that is why
        self.refusal_class = refusal_class or self.default_class
        self.cause, self.subject = cause, subject  # a factory problem's key: `factory_refused:<cause>:<subject>`
        self.file, self.line = file, line  # relative to the home's root, when known
        self.pool: str | None = None  # the runner pool the version names, once known


class IncompatibleProjectError(WorkflowLoadError):
    """
    The version does not work with this fact version: it fails `fact.sdk.check` (a `project` refusal by default).

    Its `fact` range excludes this version, a workflow does not import, or what it imports or declares is invalid.
    The worker records it as refused incompatible, so the API holds its tasks and refuses its runs (409).
    """

    default_class = RefusalClass.PROJECT


def git_error(args: list[str], cwd: Path, code: int, lines: list[str]) -> WorkflowLoadError:
    """Classify a failed git command: `access` when GitHub refuses the credential or the repository, else `machine`."""
    output = " ".join(lines)
    msg = f"git {' '.join(args)} failed ({code}) in {cwd}: {output}"
    if _ACCESS.search(output):
        return WorkflowLoadError(msg, refusal_class=RefusalClass.ACCESS)
    return WorkflowLoadError(msg, cause=GIT)


@dataclass(frozen=True)
class Refused:
    """A project version a worker refused (or, with no project, a runner's own machine), and whose problem it is."""

    project: str | None  # None: a runner's own `machine` refusal, of no project
    error: str
    home_sha: str | None = None  # the version refused, once known
    sandbox: str | None = None  # the sandbox that could not be built, if that is why
    refusal_class: RefusalClass = RefusalClass.MACHINE
    cause: str = ""  # a `machine` or `factory` refusal's cause, in its key
    subject: str = ""  # a `factory` refusal's setting, in its key (the pool, the range, the home)
    file: str | None = None
    line: int | None = None
    pool: str | None = None  # the runner pool it concerns, when known

    @property
    def settled(self) -> bool:
        """Settled by a commit (`project`, `factory`): not tried again before the home's next commit."""
        return self.refusal_class in SETTLED_CLASSES

    @property
    def incompatible(self) -> bool:
        """Whether the API holds the project's tasks: a version a commit refused, until the next one."""
        return self.settled


def refused_of(project: str, exc: Exception, home_sha: str | None = None) -> Refused:
    """Return the refusal a load failure is: its own class for a `WorkflowLoadError`, else a `machine` one."""
    if isinstance(exc, WorkflowLoadError):
        return Refused(
            project,
            str(exc),
            exc.home_sha or home_sha,
            exc.sandbox,
            exc.refusal_class,
            exc.cause,
            exc.subject,
            exc.file,
            exc.line,
            exc.pool,
        )
    cause = FILESYSTEM if isinstance(exc, OSError) else LOAD
    return Refused(project, str(exc), home_sha, getattr(exc, "sandbox", None), RefusalClass.MACHINE, cause)
