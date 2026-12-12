"""
Judge a mirrored issue's trust from the history its GraphQL read carried (`fact.core.tasks.issue_trust`).

Only an open issue labeled `fact:ready` in a task repository is judged: trust matters only to what may run. A
permission lookup that fails, or a history that shows no `fact:ready` label event yet (`LabelEventMissingError`, a timeline
GitHub has not filled), leaves it undecided (`UNDECIDED`): its row is not ready this pass, and nothing holds it.
"""

from dataclasses import replace
from typing import cast

import httpx
from fact.api.mirror.issue import UNDECIDED, UNTRUSTED, Issue, Trust
from fact.core.github import GitHubError
from fact.core.github.app import GitHubApp
from fact.core.logging import get_logger
from fact.core.task_mirror_models import MirroredTask
from fact.core.tasks.github_fields import READY_LABEL
from fact.core.tasks.issue_trust import Distrust, How, decide, trusted_actors

log = get_logger(__name__)


def _judged(issue: Issue) -> bool:
    return issue.fact_labelled and issue.state == "open" and READY_LABEL in (n.lower() for n in issue.labels)


async def judge(client: httpx.AsyncClient, app: GitHubApp, issue: Issue) -> Issue:
    """Return `issue` with its `trust` decided; one not judged, or read without its history, is returned as it is."""
    if issue.history is None or not _judged(issue):
        return issue
    try:
        bot = (await app.app_info()).slug
        distrust = await decide(issue.history, trusted_actors(client, issue.repo, bot), ready=True)
    except (GitHubError, httpx.HTTPError) as exc:
        log.warning("task_trust_undecided", task_key=issue.key, error=str(exc))
        return replace(issue, trust=UNDECIDED)
    return replace(issue, trust=Trust(decided=True, distrust=distrust))


def distrust_of(row: MirroredTask) -> Distrust | None:
    """Return who made the row's issue untrusted and how, as judged; None unless it is untrusted."""
    if row.trust != UNTRUSTED:
        return None
    return Distrust(cast("How", row.untrusted_how or "author"), row.untrusted_by)
