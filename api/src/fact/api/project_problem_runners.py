"""A project's `runner_problem` cases: one per runner of its pool that has one (`fact.api.project_problems`, case 5)."""

from fact.api.project_problem_model import ProblemCase, ProblemState, ProjectProblem, problem_of, refusal_of
from fact.core.enums import NotificationSeverity, NotificationType
from fact.core.models import Notification
from fact.core.refusals import MACHINE_REFUSED

# a runner's `machine` refusal in a few words, by its cause (`fact.worker.load_errors`)
MACHINE_PROBLEMS = {
    "docker": "Docker is not running",
    "secret": "a secret its harnesses need is missing from its environment",  # pragma: allowlist secret
    "git": "git cannot reach the project's home",
    "filesystem": "a disk or file-system error",
}
MACHINE_PROBLEM = "it cannot load the project"


def runner_problems(state: ProblemState) -> list[ProjectProblem]:
    """One problem per runner of the pool that has one: its refusals first, else what its heartbeat says."""
    if state.pool is None:
        return []
    refused: dict[str, Notification] = {}
    for item in state.notifications:
        if item.notification_type == NotificationType.RUNNER_PROBLEM and (machine := _machine_of(item)):
            refused.setdefault(machine, item)
    held = {r.machine_id: r for r in state.runners if r.hold or r.missing_secrets}
    working = [r for r in state.runners if r.machine_id not in held and r.machine_id not in refused]
    severity = NotificationSeverity.WARNING if working else NotificationSeverity.ERROR
    after = (
        " Other runners of the pool carry on." if working else " Nothing in this project runs on it until it is fixed."
    )
    found = []
    for machine in sorted(set(refused) | set(held)):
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
        problem = runner.hold.rstrip(".") if runner.hold else f"secrets {', '.join(runner.missing_secrets)} missing"
        found.append(
            ProjectProblem(
                case=ProblemCase.RUNNER_PROBLEM,
                severity=severity,
                title=f"Runner `{machine}`: {problem}.{after}",
                pool=state.pool.name,
                machine_id=machine,
            )
        )
    return [p.model_copy(update={"pool": state.pool.name}) for p in found]


def _machine_of(item: Notification) -> str | None:
    """Return the machine of a project's runner refusal, `machine_refused:<project>:<machine id>:<cause>`."""
    parts = item.dedupe_key.removeprefix(MACHINE_REFUSED).split(":")
    return parts[1] if len(parts) == 3 else None  # noqa: PLR2004 - <project>:<machine id>:<cause>
