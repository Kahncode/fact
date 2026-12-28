"""
A project's `sign_ins_differ` cases: one per pool whose connected machines lack a harness another of them signs in to.

A pool counts as having only the harnesses all its machines sign in to (`docs/spec/runner-pools.md`), so without this
problem work would silently stop going to it. How a machine signs in, a subscription or an API key, is no difference.
"""

from fact.api.project_problem_model import ProblemCase, ProblemState, ProjectProblem, pool_name
from fact.core.capacity import RunnerSeen
from fact.core.enums import NotificationSeverity, NotificationType
from fact.core.pools import GITHUB_POOL
from fact.core.sandbox_contract import HARNESS_NAMES
from fact.core.scheduler import PoolLoad

SIGN_INS_DIFFER = f"{NotificationType.SIGN_INS_DIFFER}:"  # `sign_ins_differ:<project>:<pool>`


def sign_in_problems(state: ProblemState) -> list[ProjectProblem]:
    """One warning per pool whose machines differ; none of a quiet project, as for a runner's own hold."""
    if state.quiet:
        return []
    return [
        _problem(state.project, pool, lacking)
        for pool in state.pools
        if pool.pool_type != GITHUB_POOL and (lacking := _lacking(pool.runners))
    ]


def _signed_in(runner: RunnerSeen) -> set[str]:
    return {harness for harness, sign_in in runner.harness_sign_ins.items() if sign_in != "missing"}


def _lacking(runners: list[RunnerSeen]) -> dict[str, list[str]]:
    """Return the harnesses each machine lacks and another signs in to, by machine id."""
    held = {runner.machine_id: _signed_in(runner) for runner in runners}
    anywhere = set().union(*held.values())
    return {machine: sorted(anywhere - held[machine]) for machine in sorted(held) if anywhere - held[machine]}


def _problem(project: str, pool: PoolLoad, lacking: dict[str, list[str]]) -> ProjectProblem:
    machines = "; ".join(
        f"`{machine}` lacks {_listed([HARNESS_NAMES.get(harness, harness) for harness in harnesses])}"
        for machine, harnesses in lacking.items()
    )
    where = "there" if len(lacking) == 1 else "on each"
    several = len({harness for harnesses in lacking.values() for harness in harnesses}) > 1
    return ProjectProblem(
        case=ProblemCase.SIGN_INS_DIFFER,
        severity=NotificationSeverity.WARNING,
        title=(
            f"Machines of pool `{pool_name(pool.pool)}` sign in differently: {machines}. Run `fact runner configure`"
            f" {where}: until then, no run that needs {'one of them' if several else 'it'} goes to this pool."
        ),
        dedupe_key=f"{SIGN_INS_DIFFER}{project}:{pool.pool}",
        pool=pool.pool,
    )


def _listed(names: list[str]) -> str:
    """Join names as a sentence does: "Codex", "Codex and Pi", "Claude Code, Codex and Pi"."""
    *first, last = names
    return f"{', '.join(first)} and {last}" if first else last
