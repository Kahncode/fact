"""
A project's `runner_problem` cases: one per runner of its pools that has one (`fact.api.project_problems`, case 5).

A runner held because no version of the project runs on it (`not_running_hold`) is not one while GitHub refuses fact
the project's repository: `access_refused` says why, and the runner's own hold would only point at its log.
"""

from fact.api.project_problem_model import ProblemCase, ProblemState, ProjectProblem, problem_of, refusal_of
from fact.core.capacity import RunnerSeen, not_running_hold
from fact.core.enums import NotificationSeverity, NotificationType
from fact.core.models import Notification
from fact.core.refusals import MACHINE_REFUSED

# a runner's `machine` refusal in a few words, by its cause (`fact.worker.load_errors`)
MACHINE_PROBLEMS = {
    "docker": "Docker is not running",
    "git": "git cannot reach the project's home",
    "filesystem": "a disk or file-system error",
}
MACHINE_PROBLEM = "it cannot load the project"


def runner_problems(state: ProblemState, *, access_refused: bool = False) -> list[ProjectProblem]:
    """One problem per machine of the project's pools that has one: its refusals first, else what its heartbeat says."""
    explained = not_running_hold(state.project) if access_refused else None
    if not state.pools:
        return []
    refused: dict[str, Notification] = {}
    for item in state.notifications:
        if item.notification_type == NotificationType.RUNNER_PROBLEM and (machine := _machine_of(item)):
            refused.setdefault(machine, item)
    # each machine under the first pool that lists it: a runner serving several of them is one machine
    pool_of: dict[str, str] = {}
    held: dict[str, RunnerSeen] = {}
    for pool in state.pools:
        for runner in pool.runners:
            pool_of.setdefault(runner.machine_id, pool.pool)
            if runner.hold and not state.quiet:  # a runner holds a pool whose project it does not serve
                held.setdefault(runner.machine_id, runner)
    working = set(pool_of) - set(held) - set(refused)
    severity = NotificationSeverity.WARNING if working else NotificationSeverity.ERROR
    after = (
        " The project's other runners carry on." if working else " Nothing in this project runs on it in the meantime."
    )
    found = []
    shown = {machine for machine, runner in held.items() if runner.hold != explained}
    for machine in sorted(set(refused) | shown):
        if (item := refused.get(machine)) is not None:
            cause = item.dedupe_key.rsplit(":", 1)[-1]
            problem = MACHINE_PROBLEMS.get(cause, MACHINE_PROBLEM)
            title = f"Runner `{machine}`: {problem}.{after}"
            found.append(
                problem_of(
                    ProblemCase.RUNNER_PROBLEM, severity, title, item, refusal=refusal_of(item), machine_id=machine
                )
            )
            continue
        runner = held[machine]
        problem = (runner.hold or "").rstrip(".")
        found.append(
            ProjectProblem(
                case=ProblemCase.RUNNER_PROBLEM,
                severity=severity,
                title=f"Runner `{machine}`: {problem}.{after}",
                machine_id=machine,
            )
        )
    # a refused machine no pool lists now: its refusal names no pool, the project's first stands for it
    first = state.pools[0].pool
    return [p.model_copy(update={"pool": pool_of.get(p.machine_id or "", first)}) for p in found]


def _machine_of(item: Notification) -> str | None:
    """Return the machine of a project's runner refusal, `machine_refused:<project>:<machine id>:<cause>`."""
    parts = item.dedupe_key.removeprefix(MACHINE_REFUSED).split(":")
    return parts[1] if len(parts) == 3 else None  # noqa: PLR2004 - <project>:<machine id>:<cause>
