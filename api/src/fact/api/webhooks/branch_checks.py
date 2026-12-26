"""
A `check_suite` or `check_run` completed, a `status`, or a `push` on a repository's default branch: read its checks again.

The repository's default branch checks are read again from GitHub and recorded (`fact.api.branch_checks`), and once that
changed whether it is red or what failed, the problems of each project registering it are kept at once (`keep_soon`), so
its `default_branch_red` one opens, changes or resolves. Nothing is taken from the payload but which repository and
whether it is about the default branch; a failed read changes nothing, and the task sync's pass reads it later.
"""

from fact.api.branch_checks import read_branch, registering
from fact.api.project_problem_inbox import keep_soon
from fact.api.webhooks.payloads import PUSH_EVENT, Payload, repository
from fact.api.webhooks.pushes import is_default_branch
from fact.core.github import app as github_app
from fact.core.logging import get_logger
from starlette.datastructures import State

log = get_logger(__name__)

CHECK_EVENTS = frozenset({"check_suite", "check_run", "status", PUSH_EVENT})
COMPLETED = "completed"


def on_default_branch(event: str, payload: Payload) -> bool:
    """Whether the delivery is about its repository's default branch (and, for a check, its completion)."""
    default = (payload.get("repository") or {}).get("default_branch")
    if not default:
        return False
    if event == PUSH_EVENT:
        return is_default_branch(payload)
    if event == "status":
        return any(isinstance(b, dict) and b.get("name") == default for b in payload.get("branches") or [])
    if payload.get("action") != COMPLETED:
        return False
    suite = (
        payload.get("check_suite") if event == "check_suite" else (payload.get("check_run") or {}).get("check_suite")
    )
    return isinstance(suite, dict) and suite.get("head_branch") == default


async def read_branch_checks(state: State, event: str, payload: Payload) -> list[str]:
    """Read the default branch's checks again; return the projects whose problems were kept, as it changed."""
    repo = repository(payload)
    if repo is None or not on_default_branch(event, payload):
        return []
    async with state.sessions() as session:
        projects = await registering(session, repo)
        if not projects:
            return []
        changed = await read_branch(session, github_app.shared_app(state.settings), repo)
        await session.commit()
    if not changed:
        return []
    log.info("webhook_branch_checks_changed", github_event=event, repo=repo, projects=projects)
    await keep_soon(state.settings, state.sessions, projects)
    return projects
