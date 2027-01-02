"""Case 8 of a project's problems, `usage_wait`: work waits for harnesses whose usage ran out (`fact.api.usage_waits`)."""

from fact.api.project_problem_model import ProblemCase, ProblemState, ProjectProblem, pool_name
from fact.core.enums import NotificationSeverity, NotificationType
from fact.core.harness_pauses import until_text


def usage_problems(state: ProblemState) -> list[ProjectProblem]:
    """Return the one problem of the project's work that waits for usage, naming each harness, its pool and its reason."""
    if (wait := state.usage_wait) is None:
        return []
    case, headline = ProblemCase.USAGE_WAIT, f"Work waits for usage until {until_text(wait.until)}"
    harnesses = "; ".join(f"{each.label} in pool `{pool_name(each.pool)}`: {each.reason}" for each in wait.harnesses)
    return [
        ProjectProblem(
            case=case,
            severity=NotificationSeverity.WARNING,
            title=f"{headline}: {harnesses}",
            headline=headline,
            error=harnesses,
            # its item shares a pool's pause's type, whose key ends with the case
            dedupe_key=f"{NotificationType.POOL_PAUSED}:{state.project}:{case}",
            paused_until=wait.until,
        )
    ]
