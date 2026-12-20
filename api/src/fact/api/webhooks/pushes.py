"""
A `push` event: record the head of a project's home default branch, or of its repository base's ref.

A push to a registered project's home on that repository's default branch (the payload's `repository.default_branch`)
records its head SHA and the time on the project (`home_pushed_sha`, `home_pushed_at`); a push to the branch or tag a
project's repository base names (`base_repo`, `base_ref`, as its runner last reported them) records it as the base's
(`base_pushed_sha`, `base_pushed_at`). A push to any other branch, or one deleting the ref, records nothing. The
worker's config round reads these with the project registry and loads a new version once one moved, instead of asking
GitHub (`fact.worker.config_heads`); a lost delivery only delays, as the round still asks every
`worker.config_fallback_seconds`.

`on_push` then makes live each onboarding project whose home it moved, if its `.fact/` is valid now
(`fact.api.onboarding_activation`, which reads its schedules), and reads again the schedule files of each active one
whose home default branch it moved when it touched `.fact/` (`touches_fact`, `fact.api.schedule_reads`): a project this
push made live is read once.
"""

import re
from dataclasses import dataclass, field
from datetime import UTC, datetime

from fact.api.onboarding_activation import activate_waiting
from fact.api.schedule_reads import read_active
from fact.api.webhooks.payloads import Payload, repository, touches_fact
from fact.core.logging import get_logger
from fact.core.models import Project
from sqlalchemy import func, or_, select
from starlette.datastructures import State

log = get_logger(__name__)

HEADS, TAGS = "refs/heads/", "refs/tags/"
_SHA = re.compile(r"^[0-9a-f]{40}$")


@dataclass
class Pushed:
    """The projects a push moved: those whose home default branch it moved, those whose repository base's ref."""

    homes: list[str] = field(default_factory=list)
    bases: list[str] = field(default_factory=list)

    @property
    def projects(self) -> list[str]:
        return sorted({*self.homes, *self.bases})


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


async def record_push(state: State, payload: Payload) -> Pushed:
    """Record the push on each project whose home default branch or repository base's ref it moved; return them."""
    repo, sha, name = repository(payload), pushed_head(payload), pushed_name(payload)
    pushed = Pushed()
    if repo is None or sha is None or name is None:
        return pushed
    home = is_default_branch(payload)
    now = datetime.now(UTC)
    async with state.sessions() as session:
        query = select(Project).where(
            or_(func.lower(Project.home_repo) == repo.lower(), func.lower(Project.base_repo) == repo.lower())
        )
        for project in await session.scalars(query):
            if home and project.home_repo.lower() == repo.lower():
                project.home_pushed_sha, project.home_pushed_at = sha, now
                pushed.homes.append(project.name)
            if (project.base_repo or "").lower() == repo.lower() and project.base_ref == name:
                project.base_pushed_sha, project.base_pushed_at = sha, now
                pushed.bases.append(project.name)
        await session.commit()
    if pushed.projects:
        log.info("webhook_push_recorded", repo=repo, ref=payload.get("ref"), sha=sha, projects=pushed.projects)
    return pushed


async def on_push(state: State, payload: Payload) -> None:
    """Record the push, make live the onboarding projects it made ready, read the schedules it may have changed."""
    pushed = await record_push(state, payload)
    live = await activate_waiting(state, pushed.projects)
    if pushed.homes and touches_fact(payload):
        await read_active(state, [name for name in pushed.homes if name not in live])
