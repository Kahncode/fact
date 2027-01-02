"""What a project's problem is made of, and what it is read from (`fact.api.project_problems`)."""

from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum

from fact.api.quiet import OpenWork
from fact.core.budget import DaySpend
from fact.core.enums import NotificationSeverity
from fact.core.harness_pauses import HarnessPause
from fact.core.models import Notification
from fact.core.pools import KEY_SEPARATOR
from fact.core.refusals import Refusal
from fact.core.scheduler import PoolLoad
from pydantic import BaseModel, ValidationError, model_validator


class ProblemCase(StrEnum):
    """The cases of Project problems, in their order within a severity."""

    CONFIG_REFUSED = "config_refused"
    FACTORY_HELD = "factory_held"
    ACCESS_REFUSED = "access_refused"
    REPOSITORY_TO_CONFIRM = "repository_to_confirm"  # #750: no source yet
    NO_RUNNER = "no_runner"
    RUNNER_PROBLEM = "runner_problem"
    POOL_MISCONFIGURED = "pool_misconfigured"
    DEPRECATED_CONFIG = "deprecated_config"  # #844: no source yet
    POOL_RESERVE = "pool_reserve"
    USAGE_WAIT = "usage_wait"
    BUDGET_REACHED = "budget_reached"
    PROJECT_PAUSED = "project_paused"
    POOL_PAUSED = "pool_paused"
    SIGN_INS_DIFFER = "sign_ins_differ"
    DEFAULT_BRANCH_RED = "default_branch_red"  # a warning, so after `pool_reserve` among the warnings


class ProblemLink(BaseModel):
    """Something a problem's line names, and its page on GitHub when known."""

    text: str
    url: str | None = None


class ProjectProblem(BaseModel):
    """
    One problem of a project: its banner's line, whose headline Home's row and a device show too.

    The line is `headline`, then what the case has of `file`, `error`, `checks` and `commit`, each as data so the UI
    parses nothing out of a sentence.
    """

    case: ProblemCase
    severity: NotificationSeverity
    title: str  # what is wrong and what it stops, in a sentence
    headline: str = ""  # what is wrong, first on the line; the title when not set
    file: ProblemLink | None = None  # the file to fix, at the refused commit
    error: str = ""  # the whole error, as it was sent
    checks: list[ProblemLink] = []  # a red default branch's failed checks
    commit: ProblemLink | None = None  # and the commit they failed on
    detail: str = ""  # what it says whole: a refusal's error (what Fix is prefilled with)
    dedupe_key: str | None = None  # its stored item's key (`fact.api.project_problem_items`)
    pool: str | None = None  # the pool it is about, keyed `<project>/<pool>`
    machine_id: str | None = None  # the runner it is about
    refusal: Refusal | None = None  # a refusal's: whose problem it is, its file and line
    # a usage reserve's pause, a wait for usage or a daily budget's hold: when it ends (the UI shows it in local time)
    paused_until: datetime | None = None
    reason: str = ""  # a pool pause's reason, as its sender wrote it
    # a paused project's: its runs still open, and its chats; None for any other problem
    open_runs: int | None = None
    open_chats: int | None = None

    @model_validator(mode="after")
    def _headline_is_the_title(self) -> ProjectProblem:
        if not self.headline:
            self.headline = self.title
        return self


@dataclass(frozen=True)
class RedBranch:
    """A registered repository whose default branch head has a failed check, as last read (`BranchChecks`)."""

    repo: str  # `owner/repo`, as the project registers it
    branch: str
    sha: str
    failed: list[dict[str, str]]  # each failed check: `name`, `url`


@dataclass(frozen=True)
class UsageWait:
    """The paused harnesses that hold work of a project (`fact.api.usage_waits`), and when the first of it can go on."""

    harnesses: tuple[HarnessPause, ...]
    until: datetime


@dataclass(frozen=True)
class ProblemState:
    """What a project's problems are read from."""

    project: str
    home_repo: str = ""  # `owner/repo` of its home, where its `.fact/` is
    home_branch: str = "main"  # the home's default branch: where a file is linked when no commit is known
    paused: bool = False
    quiet: bool = False  # paused with nothing open (`fact.api.quiet`): its runners do not serve it, as they should
    open_work: OpenWork = field(default_factory=OpenWork)  # a paused project's runs and chats still open
    incompatible: str = ""  # why the scheduler holds its tasks: no version of it runs ("" while one does)
    factory_problem: bool = False  # `incompatible` is a factory problem (a range only a newer fact satisfies)
    pools: list[PoolLoad] = field(default_factory=list)  # its pools, the highest priority first: runners and pause
    notifications: list[Notification] = field(default_factory=list)  # its open refusals, and the factory's naming it
    config_error: str = ""  # why the API's own read of its `.fact/project.yaml` fails to parse or validate
    red_branches: list[RedBranch] = field(default_factory=list)  # its repositories whose default branch is red
    spend: DaySpend | None = None  # its spend of the day against its daily budget; None: it sets none
    usage_wait: UsageWait | None = None  # the paused harnesses its work waits for; None: none does


def pool_name(key: str) -> str:
    """Return the pool's own name, from its key `<project>/<pool>`."""
    return key.rsplit(KEY_SEPARATOR, 1)[-1]


def refusal_of(notification: Notification) -> Refusal | None:
    try:
        return Refusal.model_validate(notification.refusal) if notification.refusal else None
    except ValidationError:
        return None


def problem_of(  # noqa: PLR0913 - what a problem from a notification is made of
    case: ProblemCase,
    severity: NotificationSeverity,
    title: str,
    item: Notification,
    *,
    refusal: Refusal | None = None,
    machine_id: str | None = None,
    headline: str = "",
    file: ProblemLink | None = None,
) -> ProjectProblem:
    return ProjectProblem(
        case=case,
        severity=severity,
        title=title,
        detail=item.body,
        dedupe_key=item.dedupe_key,
        refusal=refusal,
        machine_id=machine_id,
        headline=headline,
        file=file,
        error=item.body,
    )


def file_link(state: ProblemState, path: str | None, line: int | None, sha: str | None = None) -> ProblemLink | None:
    """Link a file of the project's home on GitHub at `sha` (its default branch when unknown), at `line`."""
    if not path or not state.home_repo:
        return None
    ref = sha or state.home_branch
    if path.endswith("/"):
        return ProblemLink(text=path, url=f"https://github.com/{state.home_repo}/tree/{ref}/{path.rstrip('/')}")
    anchor = f"#L{line}" if line else ""
    url = f"https://github.com/{state.home_repo}/blob/{ref}/{path}{anchor}"
    return ProblemLink(text=file_text(path, line), url=url)


def file_text(path: str, line: int | None) -> str:
    """Name a file and its line."""
    return f"{path}, line {line}" if line else path
