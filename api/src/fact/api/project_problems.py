"""
A project's problems: what stops or weakens the whole project (`docs/spec/project-problems.md`, Project problems).

Fifteen cases, each an error, a warning or info, read from state and never stored (`problems_of`); `GET
/api/v1/projects/{project}/problems` lists them ordered: errors, then warnings, then info, and within a severity in
the order of `ProblemCase`. The UI shows the first as the project's one banner, and Home has one row per project with a
problem a person must fix (`has_row`):

1. `config_refused`: an open `project` refusal of the project (the worker's `error`, `version_refused:<project>:...`),
   an error while no version of the project runs (the scheduler holds its tasks incompatible, `Member.incompatible`),
   else a warning: a refused version leaves the current one running. Without one, the API's own read of its
   `.fact/project.yaml` failing to parse or validate (`Member.config_error`) is the same error; a read failing for another reason (GitHub unreachable) is no problem.
2. `factory_held`: a factory problem holds the project (a `fact` range only a newer fact satisfies, or an open
   `factory_refused:` refusal naming it): an error. The refusal's item is the factory's own, in Home's Factory section.
`access_refused`, after case 2: GitHub refuses fact the project's home or base, an open `access` refusal of the worker
   (`version_refused:<project>:...`): an error while no runner runs the project, else a warning; the hold of a runner
   it keeps from running the project is not listed beside it (`fact.api.project_problem_runners`).
3. `repository_to_confirm` (#750) and 6. `deprecated_config` (#844): no source yet, so never listed.
4. `no_runner`: no runner of any of the project's pools is connected (a `github` pool has none of its own): an error; never of a quiet
   project (`fact.api.quiet`), which no runner serves.
5. `runner_problem`: a connected runner of one of its pools holds its slots (Docker down), or an open `machine` refusal
   of a runner of one, addressed to the project (`machine_refused:<project>:<machine>:<cause>`,
   `fact.api.routers.runner_refusals`); one per machine, an error while no runner of its pool can take work, else a
   warning.
`pool_misconfigured`, after case 5: fact paused one of its pools for a runner configuration error a step raised, a
   machine not set up for its work, or for an error a workflow's code raised, whose file and line are its `refusal`'s
   (`fact.api.routers.runner_configuration`), until a person resumes it; one per pool: an error.
7. `pool_reserve`: one of its pools is paused by a runner's usage reserve, until its reset: a warning.
`usage_wait`, after case 7: a run or a ready task waits for paused harnesses alone (`fact.api.usage_waits`): a warning.
8. `budget_reached`: the project spent the daily budget (`fact.api.budgets`), held until 00:00 UTC unless an admin
   lifted it for today: a warning.
9. `project_paused`: the project is paused: info; it counts the runs and the chats still open.
10. `pool_paused`: one of its pools is paused by a person: info.
`sign_ins_differ`, after case 10: a connected machine of one of its pools lacks a harness another one signs in to; one
   per pool, never of a quiet project: a warning.
11. `default_branch_red`: a registered repository's default branch head has a failed check run or status, as last
   read (`fact.api.branch_checks`, never GitHub from here): a warning per repository, informational (no action).

Each problem is stored as a notification no Inbox lists (`fact.api.project_problem_items`), which Home's rows
(`fact.api.project_problem_rows`) and the devices read; its title and severity are the ones computed here
(`fact.api.project_problem_inbox`).

The problem's model and state are in `fact.api.project_problem_model`, case 5 in `fact.api.project_problem_runners`,
`sign_ins_differ` in `fact.api.project_problem_sign_ins`, case 11 in `fact.api.project_problem_branches`.
"""

from collections.abc import Iterable
from datetime import UTC

from fact.api.project_problem_branches import red_branch_problems
from fact.api.project_problem_items import CONFIG_UNREADABLE, FACTORY_HELD
from fact.api.project_problem_model import (
    ProblemCase,
    ProblemLink,
    ProblemState,
    ProjectProblem,
    file_link,
    file_text,
    pool_name,
    problem_of,
    refusal_of,
)
from fact.api.project_problem_runners import runner_problems
from fact.api.project_problem_sign_ins import sign_in_problems
from fact.api.project_problem_usage import usage_problems
from fact.core.enums import NotificationSeverity, NotificationType
from fact.core.models import Notification
from fact.core.pool_pause import PoolPause, split_machine_reason
from fact.core.pools import GITHUB_POOL
from fact.core.refusals import (
    FACTORY_REFUSED,
    VERSION_REFUSED,
    Refusal,
    RefusalClass,
)

CASE_ORDER = list(ProblemCase)
SEVERITY_ORDER = (NotificationSeverity.ERROR, NotificationSeverity.WARNING, NotificationSeverity.INFO)

PROJECT_YAML = ".fact/project.yaml"
# the cases that always have a row on Home (`has_row`)
TO_FIX = frozenset(
    {
        ProblemCase.CONFIG_REFUSED,
        ProblemCase.ACCESS_REFUSED,
        ProblemCase.REPOSITORY_TO_CONFIRM,
        ProblemCase.NO_RUNNER,
        ProblemCase.POOL_MISCONFIGURED,
        ProblemCase.SIGN_INS_DIFFER,
        ProblemCase.DEFAULT_BRANCH_RED,
    }
)


def _version_refusals(state: ProblemState, refusal_class: RefusalClass) -> list[tuple[Notification, Refusal]]:
    """Return the project's open refusals of a version by a worker, of one class."""
    return [
        (item, refusal)
        for item in state.notifications
        if item.dedupe_key.startswith(VERSION_REFUSED)
        and item.notification_type == NotificationType.ERROR
        and (refusal := refusal_of(item)) is not None
        and refusal.refusal_class == refusal_class
    ]


def _access_refused(state: ProblemState) -> list[ProjectProblem]:
    """GitHub refuses fact the project's home or base: an error while no connected runner runs the project."""
    if any(not runner.hold for pool in state.pools for runner in pool.runners):
        severity, then = NotificationSeverity.WARNING, "runs use the previous version"
    else:
        severity, then = NotificationSeverity.ERROR, "nothing in this project runs until fact can read it"
    title = f"GitHub refuses fact a repository of {state.project}: {then}."
    return [
        problem_of(ProblemCase.ACCESS_REFUSED, severity, title, item, refusal=refusal)
        for item, refusal in _version_refusals(state, RefusalClass.ACCESS)
    ]


def _config_refused(state: ProblemState) -> list[ProjectProblem]:
    found = []
    severity = NotificationSeverity.ERROR if state.incompatible else NotificationSeverity.WARNING
    for item, refusal in _version_refusals(state, RefusalClass.PROJECT):
        if severity == NotificationSeverity.ERROR:
            title = f"The worker refused `.fact/` of {state.project}: no version of it runs until it is fixed."
            headline = "`.fact/` refused, no version of it runs until it is fixed"
        else:
            title = f"The worker refused the newest `.fact/` of {state.project}: runs use the previous version."
            headline = "Newest `.fact/` refused, runs use the previous version"
        file = file_link(state, refusal.file or ".fact/", refusal.line, refusal.home_sha)
        found.append(
            problem_of(ProblemCase.CONFIG_REFUSED, severity, title, item, refusal=refusal, headline=headline, file=file)
        )
    if not found and state.config_error:  # a worker's refusal says it already, from the version it loaded
        found.append(_config_unreadable(state))
    return found


def _config_unreadable(state: ProblemState) -> ProjectProblem:
    """Case 1 from the API's own read: its `.fact/project.yaml` does not parse or validate, whatever a worker loaded."""
    return ProjectProblem(
        case=ProblemCase.CONFIG_REFUSED,
        severity=NotificationSeverity.ERROR,
        title=f"fact cannot read `{PROJECT_YAML}` of {state.project}: nothing of it runs until it is fixed.",
        headline="fact cannot read the project's config, nothing of it runs until it is fixed",
        file=file_link(state, PROJECT_YAML, None),
        error=state.config_error,
        detail=state.config_error,
        dedupe_key=f"{CONFIG_UNREADABLE}{state.project}",
        refusal=Refusal(refusal_class=RefusalClass.PROJECT, file=PROJECT_YAML),
    )


def _factory_held(state: ProblemState) -> list[ProjectProblem]:
    error = NotificationSeverity.ERROR
    found = [
        problem_of(ProblemCase.FACTORY_HELD, error, f"Held by a factory problem: {item.title}.", item)
        for item in state.notifications
        if item.dedupe_key.startswith(FACTORY_REFUSED)
    ]
    if not found and state.factory_problem and state.incompatible:
        found.append(
            ProjectProblem(
                case=ProblemCase.FACTORY_HELD,
                severity=error,
                title=_held(state.incompatible),
                dedupe_key=f"{FACTORY_HELD}{state.project}",
            )
        )
    return found


def _held(why: str) -> str:
    return f"Held by a factory problem: {why.rstrip('.')}. Whoever runs the factory fixes it."


def _pool_problems(state: ProblemState) -> list[ProjectProblem]:
    found = []
    served = [p for p in state.pools if p.pool_type != GITHUB_POOL]
    if served and not state.quiet and not any(p.runners for p in state.pools):
        where = "the project's pool" if len(served) == 1 else "one of the project's pools"
        found.append(
            ProjectProblem(
                case=ProblemCase.NO_RUNNER,
                severity=NotificationSeverity.ERROR,
                title=f"No runner connected: nothing in this project runs until a machine joins {where}.",
                dedupe_key=f"{NotificationType.NO_RUNNER}:{state.project}",
                pool=served[0].pool,
            )
        )
    found += [_paused(state, pool.pause) for pool in state.pools if pool.pause is not None]
    return found


def _paused(state: ProblemState, pause: PoolPause) -> ProjectProblem:
    """Return the pool's pause as the problem of who set it: fact (a machine or a workflow to fix), a reserve or a person."""
    name, refusal = pool_name(pause.pool), None
    headline, error, file = "", "", None
    if pause.misconfigured and pause.file is not None:
        case, severity = ProblemCase.POOL_MISCONFIGURED, NotificationSeverity.ERROR
        title = f"Runner pool `{name}` paused by an error in a workflow's code: {pause.reason}"
        refusal = Refusal(refusal_class=RefusalClass.PROJECT, file=pause.file, line=pause.line)
        headline = f"Workflow code error stops pool `{name}`"
        # a base's or fact's own file is not in the home: named, never linked
        if pause.home_sha:
            file = file_link(state, pause.file, pause.line, pause.home_sha)
        else:
            file = ProblemLink(text=file_text(pause.file, pause.line))
        error = pause.reason.removeprefix(f"{pause.file}, line {pause.line}: ")  # as the run's `CodeError` writes it
    elif pause.misconfigured:
        case, severity = ProblemCase.POOL_MISCONFIGURED, NotificationSeverity.ERROR
        title = f"Runner pool `{name}` paused until the runner is set up: {pause.reason}"
        machine, error = split_machine_reason(pause.reason)
        where = f": `{machine}`, pool `{name}`" if machine else f", pool `{name}`"
        headline = f"Runner not set up{where}"
    elif pause.paused_until is not None:
        until = f"{pause.paused_until.astimezone(UTC):%Y-%m-%d %H:%M} UTC"
        case, severity = ProblemCase.POOL_RESERVE, NotificationSeverity.WARNING
        title = f"Runner pool `{name}` paused by the usage reserve until {until}: {pause.reason}"
    else:
        case, severity = ProblemCase.POOL_PAUSED, NotificationSeverity.INFO
        who = pause.set_by.removeprefix("person ")
        title = f'Runner pool `{name}` paused by {who}: "{pause.reason}"'
    return ProjectProblem(
        case=case,
        severity=severity,
        title=title,
        detail=pause.reason if pause.misconfigured else "",
        dedupe_key=f"{NotificationType.POOL_PAUSED}:{state.project}:{pause.pool}:{case}",
        headline=headline,
        file=file,
        error=error,
        pool=pause.pool,
        paused_until=pause.paused_until,
        reason=pause.reason,
        refusal=refusal,
    )


def _budget_reached(state: ProblemState) -> list[ProjectProblem]:
    """Case 8: the project spent the daily budget and no admin lifted it for today."""
    spend = state.spend
    if spend is None or not spend.held:
        return []
    title = (
        f"Daily budget of ${spend.budget_usd:.2f} reached (${spend.spent_usd:.2f} spent today): no new task starts and"
        " runs in progress hold at their next runner step until 00:00 UTC."
    )
    return [
        ProjectProblem(
            case=ProblemCase.BUDGET_REACHED,
            severity=NotificationSeverity.WARNING,
            title=title,
            dedupe_key=f"{NotificationType.BUDGET_REACHED}:{state.project}",
            paused_until=spend.resets_at,
        )
    ]


def rank(case: ProblemCase, severity: NotificationSeverity) -> tuple[int, int]:
    """Errors, then warnings, then info; within a severity, in the cases' order."""
    return SEVERITY_ORDER.index(severity), CASE_ORDER.index(case)


def has_row(case: ProblemCase, severity: NotificationSeverity) -> bool:
    """
    Whether a person must fix the problem, so Home has a row for it and a device is notified of it.

    Never a pause, whoever set it, nor what the factory's own item says; a runner's problem only while it stops a pool.
    """
    return case in TO_FIX or (case == ProblemCase.RUNNER_PROBLEM and severity == NotificationSeverity.ERROR)


def ordered(problems: Iterable[ProjectProblem]) -> list[ProjectProblem]:
    """Sort the most severe first (`rank`; a stable sort keeps the rest)."""
    return sorted(problems, key=lambda p: rank(p.case, p.severity))


def problems_of(state: ProblemState) -> list[ProjectProblem]:
    """Every problem of the project, ordered (`ordered`)."""
    refused = _access_refused(state)
    found = [*_config_refused(state), *_factory_held(state), *refused, *_pool_problems(state)]
    found += runner_problems(state, access_refused=bool(refused))
    found += [*usage_problems(state), *_budget_reached(state), *sign_in_problems(state), *red_branch_problems(state)]
    if state.paused:
        found.append(
            ProjectProblem(
                case=ProblemCase.PROJECT_PAUSED,
                severity=NotificationSeverity.INFO,
                title=f"{state.project} is paused: fact starts nothing by itself.",
                dedupe_key=f"{NotificationType.PROJECT_PAUSED}:{state.project}",
                open_runs=state.open_work.runs,
                open_chats=state.open_work.chats,
            )
        )
    return ordered(found)
