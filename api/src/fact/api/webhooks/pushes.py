"""
A `push` event: record the head of a project's home default branch, or of its repository base's ref.

A push to a registered project's home on that repository's default branch (the payload's `repository.default_branch`)
records its head SHA and the time on the project (`home_pushed_sha`, `home_pushed_at`); a push to the branch or tag a
project's repository base names (`base_repo`, `base_ref`, as its runner last reported them) records it as the base's
(`base_pushed_sha`, `base_pushed_at`). A push to any other branch, or one deleting the ref, records nothing. The
worker's config round reads these with the project registry and loads a new version once one moved, instead of asking
GitHub (`fact.worker.config_heads`); a lost delivery only delays, as the round still asks every
`worker.config_fallback_seconds`.
"""

import re
from datetime import UTC, datetime

from fact.api.webhooks.payloads import Payload, repository
from fact.core.logging import get_logger
from fact.core.models import Project
from sqlalchemy import func, or_, select
from starlette.datastructures import State

log = get_logger(__name__)

HEADS, TAGS = "refs/heads/", "refs/tags/"
_SHA = re.compile(r"^[0-9a-f]{40}$")


def pushed_head(payload: Payload) -> str | None:
    """Return the commit a push left its ref at; None when it deleted the ref or names no commit."""
    if payload.get("deleted"):
        return None
    commit = payload.get("head_commit")
    sha = commit.get("id") if isinstance(commit, dict) else payload.get("after")  # a tag's commit, never its object
    return sha if isinstance(sha, str) and _SHA.match(sha) else None


def pushed_name(payload: Payload) -> str | None:
    """Return the branch or tag a push moved, by its short name (`main`, `v1`); None for another ref."""
    ref = str(payload.get("ref") or "")
    for prefix in (HEADS, TAGS):
        if ref.startswith(prefix):
            return ref.removeprefix(prefix)
    return None


def is_default_branch(payload: Payload) -> bool:
    """Return whether the push moved its repository's default branch."""
    default = (payload.get("repository") or {}).get("default_branch")
    return bool(default) and payload.get("ref") == f"{HEADS}{default}"


async def record_push(state: State, payload: Payload) -> list[str]:
    """Record the push on each project whose home default branch or repository base's ref it moved; return them."""
    repo, sha, name = repository(payload), pushed_head(payload), pushed_name(payload)
    if repo is None or sha is None or name is None:
        return []
    home = is_default_branch(payload)
    now, recorded = datetime.now(UTC), []
    async with state.sessions() as session:
        query = select(Project).where(
            or_(func.lower(Project.home_repo) == repo.lower(), func.lower(Project.base_repo) == repo.lower())
        )
        for project in await session.scalars(query):
            if home and project.home_repo.lower() == repo.lower():
                project.home_pushed_sha, project.home_pushed_at = sha, now
                recorded.append(project.name)
            if (project.base_repo or "").lower() == repo.lower() and project.base_ref == name:
                project.base_pushed_sha, project.base_pushed_at = sha, now
                recorded.append(project.name)
        await session.commit()
    if recorded:
        log.info("webhook_push_recorded", repo=repo, ref=payload.get("ref"), sha=sha, projects=sorted(set(recorded)))
    return sorted(set(recorded))
