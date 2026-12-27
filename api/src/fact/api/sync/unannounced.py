"""
What a pass puts on the to-read list that no event, change or comparison would: open issues alone, never a closed one.

- An open ready issue whose trust is undecided (a permission lookup failed, or GitHub had not shown its `fact:ready`
  label event yet: `fact.api.mirror.trust`), so it runs at the next pass that can decide.
- An open task with a link GitHub did not show: nothing tells when its repository comes within reach.
- An issue whose state was never read.
- An issue a task names in a repository the pass does not read (`SyncedRepos.asleep`, or one no project syncs): its
  changes are not listed, and the task waits on its state.
- A task left open in a repository no project syncs any more: read again, it is no longer one.
"""

from fact.api.mirror import to_read
from fact.api.mirror.compute import labels_name
from fact.api.mirror.links import named_outside
from fact.api.mirror.repos import SyncedRepos
from fact.core.task_mirror_models import MirroredTask
from fact.core.tasks.github_fields import READY_LABEL
from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession


async def list_unannounced(session: AsyncSession, synced: SyncedRepos) -> set[str]:
    """Put them on the list and commit; return their repositories, lower-cased."""
    repo, state = func.lower(MirroredTask.repo), MirroredTask.state
    asleep = sorted(synced.asleep)
    awake = sorted(synced.github.keys() - synced.asleep)
    undecided = and_(MirroredTask.trust.is_(None), state == "open", labels_name(READY_LABEL))
    hidden = or_(MirroredTask.hidden_blocker.is_(True), MirroredTask.hidden_sub_issue.is_(True))
    task = and_(MirroredTask.minimal.is_(False), repo.not_in(asleep))
    query = (
        select(MirroredTask.key, repo)
        .where(MirroredTask.repo.is_not(None), or_(state.is_(None), state != "closed"))
        .where(
            or_(
                and_(task, repo.in_(awake), or_(undecided, hidden)),
                and_(state.is_(None), repo.in_(awake)),
                and_(repo.not_in(awake), or_(task, named_outside(asleep))),
            )
        )
    )
    found = (await session.execute(query)).all()
    await to_read.add(session, [key for key, _ in found])
    await session.commit()
    return {repo for _, repo in found}
