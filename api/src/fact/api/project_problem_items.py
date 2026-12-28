"""
A project problem as a stored notification: which case an item is, and which notifications are problems at all.

A problem is stored so that Home's rows (`fact.api.project_problem_rows`), the devices (`fact.api.push`) and `starved`
read every project's in one query; no Inbox lists it (`is_problem`, `docs/spec/project-problems.md`). A worker's
refusals are its own notifications; the others are kept from state (`fact.api.project_problem_inbox`), keyed by project
and cause: `KEPT_PREFIXES`.
"""

from fact.api.project_problem_branches import DEFAULT_BRANCH_RED
from fact.api.project_problem_model import ProblemCase, ProjectProblem
from fact.api.project_problem_sign_ins import SIGN_INS_DIFFER
from fact.core.enums import NotificationSeverity, NotificationType
from fact.core.models import Notification
from fact.core.refusals import MACHINE_REFUSED, VERSION_REFUSED, RefusalClass
from sqlalchemy import ColumnElement, and_, func, or_

CONFIG_UNREADABLE = "config_unreadable:"  # `config_unreadable:<project>`: the API's own read of its config failed
FACTORY_HELD = "factory_held:"  # `factory_held:<project>`: held by the factory with no refusal of a worker naming it
RUNNER_HELD = f"{NotificationType.RUNNER_PROBLEM}:"  # `runner_problem:<project>:<machine>`: its heartbeat says why

# the notification type of each case whose item is kept here (the workers' refusals share two of them, not their keys)
KEPT: dict[ProblemCase, NotificationType] = {
    ProblemCase.CONFIG_REFUSED: NotificationType.ERROR,
    ProblemCase.FACTORY_HELD: NotificationType.ERROR,
    ProblemCase.NO_RUNNER: NotificationType.NO_RUNNER,
    ProblemCase.RUNNER_PROBLEM: NotificationType.RUNNER_PROBLEM,
    ProblemCase.POOL_MISCONFIGURED: NotificationType.POOL_PAUSED,
    ProblemCase.POOL_RESERVE: NotificationType.POOL_PAUSED,
    ProblemCase.BUDGET_REACHED: NotificationType.BUDGET_REACHED,
    ProblemCase.PROJECT_PAUSED: NotificationType.PROJECT_PAUSED,
    ProblemCase.POOL_PAUSED: NotificationType.POOL_PAUSED,
    ProblemCase.SIGN_INS_DIFFER: NotificationType.SIGN_INS_DIFFER,
    ProblemCase.DEFAULT_BRANCH_RED: NotificationType.DEFAULT_BRANCH_RED,
}
KEPT_PREFIXES = (
    CONFIG_UNREADABLE,
    FACTORY_HELD,
    RUNNER_HELD,
    f"{NotificationType.NO_RUNNER}:",
    f"{NotificationType.POOL_PAUSED}:",
    f"{NotificationType.BUDGET_REACHED}:",
    f"{NotificationType.PROJECT_PAUSED}:",
    SIGN_INS_DIFFER,
    DEFAULT_BRANCH_RED,
)
PROBLEM_TYPES = frozenset(KEPT.values()) - {NotificationType.ERROR}  # the types only a problem has
# the case of a worker's refusal of a version, by its class
REFUSED_CASES = {
    RefusalClass.PROJECT.value: ProblemCase.CONFIG_REFUSED,
    RefusalClass.ACCESS.value: ProblemCase.ACCESS_REFUSED,
}
_PAUSES = (NotificationType.POOL_PAUSED, NotificationType.BUDGET_REACHED, NotificationType.PROJECT_PAUSED)


def is_kept(problem: ProjectProblem) -> bool:
    """Whether the problem's item is kept here (`keep_notifications`), not a worker's own."""
    return problem.case in KEPT and (problem.dedupe_key or "").startswith(KEPT_PREFIXES)


def is_problem() -> ColumnElement[bool]:
    """Match the notifications that are a project's problems, resolved ones too: never null, so it can be negated."""
    item = Notification
    refused = and_(
        item.dedupe_key.startswith(VERSION_REFUSED, autoescape=True),
        func.coalesce(item.refusal["class"].as_string(), "").in_(sorted(REFUSED_CASES)),
    )
    kept = (item.dedupe_key.startswith(prefix, autoescape=True) for prefix in (CONFIG_UNREADABLE, FACTORY_HELD))
    error = and_(item.notification_type == NotificationType.ERROR, or_(refused, *kept))
    return or_(item.notification_type.in_(sorted(PROBLEM_TYPES)), error)


def holds_runs() -> ColumnElement[bool]:
    """Match a project's notifications that say why nothing of it runs: an error or a pause, never what only warns."""
    item = Notification
    version = item.dedupe_key.startswith(VERSION_REFUSED, autoescape=True)  # one sent with no class too
    stopped = and_(item.severity == NotificationSeverity.ERROR, or_(is_problem(), version))
    return or_(item.notification_type.in_(_PAUSES), stopped)


def case_of(notification_type: str, key: str, refusal_class: str | None) -> ProblemCase:
    """Return the case of a stored problem (`is_problem`), `refusal_class` its refusal's."""
    if notification_type == NotificationType.ERROR:
        if key.startswith(FACTORY_HELD):
            return ProblemCase.FACTORY_HELD
        return REFUSED_CASES.get(refusal_class or "", ProblemCase.CONFIG_REFUSED)
    if notification_type == NotificationType.POOL_PAUSED:  # `pool_paused:<project>:<pool>:<case>`
        return ProblemCase(key.rsplit(":", 1)[-1])
    return ProblemCase(notification_type)


def machine_of(key: str) -> str | None:
    """Return the machine of a runner's problem: a refusal's (`machine_refused:<project>:<machine>:<cause>`) or kept here."""
    if key.startswith(RUNNER_HELD):
        return key.split(":", 2)[-1]
    parts = key.split(":")
    return parts[2] if key.startswith(MACHINE_REFUSED) and len(parts) == 4 else None  # noqa: PLR2004
