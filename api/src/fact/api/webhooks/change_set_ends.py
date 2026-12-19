"""
A `pull_request` `closed` delivery: record at once the end of the open change sets of finished runs holding that PR.

No workflow is left to record a finished run's change set (an AI edit's or a setup's open PR, a run that ended with a
PR open), and `wake_runs` signals only open runs. So the change sets of finished runs holding the PR are recorded here,
through the task sync's own code (`fact.api.sync.pull_requests.record_if_ended`): each of its PRs read from GitHub, its
end recorded only once all merged or closed, how it merged, its `prs_ready` resolved, an AI edit's task closed. The
task sync's pull requests phase stays the backstop: a read that fails here is logged, and its next pass records it; a
change set recorded here is no longer `open`, so that pass changes nothing.
"""

import httpx
from fact.api.sync.budget import Budgets
from fact.api.sync.pull_requests import PrReads, finished_open_change_sets, record_if_ended
from fact.api.webhooks.payloads import Payload, repository
from fact.core.gates import wake_target
from fact.core.github import GitHubError
from fact.core.github import app as github_app
from fact.core.logging import get_logger
from fact.core.models import RunOutputRow
from starlette.datastructures import State

log = get_logger(__name__)

PULL_REQUEST_EVENT = "pull_request"


def closed_pr(event: str, payload: Payload) -> tuple[str, int] | None:
    """Return the repository and number of the PR a `pull_request` `closed` delivery is about; None for any other."""
    if event != PULL_REQUEST_EVENT or payload.get("action") != "closed":
        return None
    repo, number = repository(payload), (payload.get("pull_request") or {}).get("number")
    return (repo, number) if repo is not None and isinstance(number, int) else None


def _holds(row: RunOutputRow, repo: str, number: int) -> bool:
    wanted = wake_target(repo, number)
    return any(
        wake_target(str(pr.get("repo", "")), int(pr.get("number", 0))) == wanted for pr in row.data.get("prs", [])
    )


async def record_change_set_ends(state: State, event: str, payload: Payload) -> list[str]:
    """Record the end of each finished run's open change set holding the closed PR; return their run ids."""
    if (closed := closed_pr(event, payload)) is None:
        return []
    repo, number = closed
    ended: list[str] = []
    async with state.sessions() as session:
        rows = [r for r in (await session.scalars(finished_open_change_sets())).all() if _holds(r, repo, number)]
        if not rows:
            return []
        reads = PrReads(session, github_app.shared_app(state.settings), Budgets(state.settings.task_sync.rate_floor))
        for row in rows:
            try:
                if await record_if_ended(reads, row):
                    await session.commit()
                    ended.append(row.run_id)
            except (GitHubError, httpx.HTTPError) as exc:  # the task sync's next pass reads it again
                log.warning("webhook_change_set_end_failed", run_id=row.run_id, error=str(exc))
    log.info("webhook_change_sets_ended", repo=repo, number=number, runs=ended)
    return ended
