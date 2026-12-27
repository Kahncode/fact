"""
A project's `runner_problem` cases: one per runner of its pools that has one (`fact.api.project_problems`, case 5).

A runner still loading the project (`ServingState.LOADING`) is no problem. One whose load failed (`FAILED`, or a runner
sending no state held by `not_running_hold`) is not one while GitHub refuses fact the project's repository:
`access_refused` says why.
"""

from collections.abc import Mapping

from fact.api.project_problem_items import RUNNER_HELD, machine_of
from fact.api.project_problem_model import ProblemCase, ProblemState, ProjectProblem, problem_of, refusal_of
from fact.core.capacity import RunnerSeen, ServingState, not_running_hold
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


def runner_problems(state: ProblemState, *, access_refused: bool = False) -> list[ProjectProblem]:
    """One problem per machine of the project's pools that has one: its refusals first, else what its heartbeat says."""
    if not state.pools:
        return []
    served = {pool.pool for pool in state.pools if pool.pool_type != GITHUB_POOL}
    refused: dict[str, Notification] = {}
    named: dict[str, set[str | None]] = {}  # the pools each machine's refusals name, None for one that names none
    for item in state.notifications:
        if item.dedupe_key.startswith(MACHINE_REFUSED) and (machine := machine_of(item.dedupe_key)):
            refused.setdefault(machine, item)
            refusal = refusal_of(item)
            pool = refusal.pool if refusal is not None and refusal.pool in served else None
            named.setdefault(machine, set()).add(pool)
    pools_of, held, working = _pools_without(state, named)
    # a machine that only could not load the project is left out while the refused repository says why
    shown = {
        machine for machine, runner in held.items() if not (access_refused and _cannot_load(state.project, runner))
    }
    found = []
    for machine in sorted({*refused, *shown}):
        # a refused machine no pool lists now: the pools its refusals name
        pools = pools_of.get(machine) or sorted(pool for pool in named.get(machine, ()) if pool)
        stopped = [pool for pool in pools if pool not in working]
        # its pool unknown, any of the project's could be it: held only while none of them works
        stops = bool(stopped) if pools else bool(served) and not working
        hold = (held[machine].hold or "") if machine in held else ""
        problem = _problem(state, machine, refused.get(machine), hold, stopped=stops)
        found.append(problem.model_copy(update={"pool": next(iter(stopped or pools), None)}))
    return found


def _pools_without(
    state: ProblemState, named: Mapping[str, set[str | None]]
) -> tuple[dict[str, list[str]], dict[str, RunnerSeen], set[str]]:
    """
    Return the pools each machine with a problem takes no work of, the held machines, and the pools that work.

    A refused machine (`named`: the pools its refusals name) takes no work of those pools and of the ones it holds, and
    works in its others; with a refusal that names none and nothing held, it takes no work of any. A runner still
    loading the project has no problem, and makes no pool work yet.
    """
    pools_of: dict[str, list[str]] = {}
    held: dict[str, RunnerSeen] = {}
    working = set()
    for pool in state.pools:
        for runner in pool.runners:
            if _holds(state, runner):
                held.setdefault(runner.machine_id, runner)
    for pool in state.pools:
        for runner in pool.runners:
            machine = runner.machine_id
            pools = named.get(machine, set())
            if _holds(state, runner) or pool.pool in pools or (None in pools and machine not in held):
                pools_of.setdefault(machine, []).append(pool.pool)
            elif runner.serving_state != ServingState.LOADING:
                working.add(pool.pool)
    return pools_of, held, working


def _holds(state: ProblemState, runner: RunnerSeen) -> bool:
    """Whether the runner holds its slots for a problem: not while it loads the project, nor as it should when quiet."""
    return bool(runner.hold) and runner.serving_state != ServingState.LOADING and not state.quiet


def _cannot_load(project: str, runner: RunnerSeen) -> bool:
    """Whether the runner holds only because it could not load the project."""
    return runner.serving_state == ServingState.FAILED or runner.hold == not_running_hold(project)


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
