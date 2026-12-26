"""A project's `runner_problem` cases: one per runner of its pools that has one (`fact.api.project_problems`, case 5)."""

from collections.abc import Collection

from fact.api.project_problem_items import RUNNER_HELD, machine_of
from fact.api.project_problem_model import ProblemCase, ProblemState, ProjectProblem, problem_of, refusal_of
from fact.core.enums import NotificationSeverity
from fact.core.models import Notification
from fact.core.pools import GITHUB_POOL
from fact.core.refusals import MACHINE_REFUSED

# a runner's `machine` refusal in a few words, by its cause (`fact.worker.load_errors`)
MACHINE_PROBLEMS = {
    "docker": "Docker is not running",
    "git": "git cannot reach the project's home",
    "filesystem": "a disk or file-system error",
}
MACHINE_PROBLEM = "it cannot load the project"


def runner_problems(state: ProblemState) -> list[ProjectProblem]:
    """One problem per machine of the project's pools that has one: its refusals first, else what its heartbeat says."""
    if not state.pools:
        return []
    refused: dict[str, Notification] = {}
    for item in state.notifications:
        if item.dedupe_key.startswith(MACHINE_REFUSED) and (machine := machine_of(item.dedupe_key)):
            refused.setdefault(machine, item)
    pools_of, holds, working = _pools_without(state, refused)
    served = {pool.pool for pool in state.pools if pool.pool_type != GITHUB_POOL}
    found = []
    for machine in sorted({*refused, *holds}):
        refusal = refusal_of(refused[machine]) if machine in refused else None
        named = [refusal.pool] if refusal is not None and refusal.pool in served else []
        pools = pools_of.get(machine) or named  # a refused machine no pool lists now: the pool its refusal names
        stopped = [pool for pool in pools if pool not in working]
        # its pool unknown, any of the project's could be it: held only while none of them works
        held = bool(stopped) if pools else bool(served) and not working
        problem = _problem(state, machine, refused.get(machine), holds.get(machine, ""), stopped=held)
        found.append(problem.model_copy(update={"pool": next(iter(stopped or pools), None)}))
    return found


def _pools_without(
    state: ProblemState, refused: Collection[str]
) -> tuple[dict[str, list[str]], dict[str, str], set[str]]:
    """Return the pools each machine with a problem takes no work of, why each other than `refused` says, the pools that work."""
    pools_of: dict[str, list[str]] = {}
    holds: dict[str, str] = {}
    working = set()
    for pool in state.pools:
        for runner in pool.runners:
            hold = "" if state.quiet else runner.hold  # a runner holds a pool whose project it does not serve
            if not hold and runner.machine_id not in refused:
                working.add(pool.pool)
                continue
            pools_of.setdefault(runner.machine_id, []).append(pool.pool)
            if hold:
                holds.setdefault(runner.machine_id, hold)
    return pools_of, holds, working


def _problem(
    state: ProblemState, machine: str, item: Notification | None, hold: str, *, stopped: bool
) -> ProjectProblem:
    """Return the machine's problem, `stopped` when no runner of one of its pools can take work: an error."""
    severity = NotificationSeverity.ERROR if stopped else NotificationSeverity.WARNING
    after = " Nothing in this project runs on it in the meantime." if stopped else " The pool's other runners carry on."
    if item is None:
        return ProjectProblem(
            case=ProblemCase.RUNNER_PROBLEM,
            severity=severity,
            title=f"Runner `{machine}`: {hold.rstrip('.')}.{after}",
            dedupe_key=f"{RUNNER_HELD}{state.project}:{machine}",
            machine_id=machine,
        )
    problem = MACHINE_PROBLEMS.get(item.dedupe_key.rsplit(":", 1)[-1], MACHINE_PROBLEM)
    title = f"Runner `{machine}`: {problem}.{after}"
    return problem_of(ProblemCase.RUNNER_PROBLEM, severity, title, item, refusal=refusal_of(item), machine_id=machine)
