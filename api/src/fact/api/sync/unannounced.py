"""
What a pass puts on the to-read list that no event, change or comparison would: open issues alone, never a closed one.

In the repositories the pass reads (`SyncContext.repos`):

- An open ready issue whose trust is undecided (a permission lookup failed, or GitHub had not shown its `fact:ready`
  label event yet: `fact.api.mirror.trust`), so it runs at the next pass that can decide.
- An open task with a link GitHub did not show: nothing tells when its repository comes within reach.
- An issue whose state was never read.

In any other:

- An issue one of the project's tasks names, in a repository no awake project syncs: no other pass lists its changes,
  and the task waits on its state.
- A task of the project left open in a repository its config no longer names: read again, it is no longer one.
"""

from fact.api.mirror import to_read
from fact.api.mirror.compute import labels_name
from fact.api.mirror.links import named_by
from fact.api.quiet import is_quiet
from fact.api.sync.budget import SyncContext
from fact.core.enums import ProjectStatus
from fact.core.models import Project
from fact.core.task_mirror_models import MirroredTask
from fact.core.tasks.github_fields import READY_LABEL
from sqlalchemy import ColumnElement, and_, exists, func, not_, or_, select


def _named(ctx: SyncContext) -> ColumnElement[bool]:
    """Match the issues the project's tasks name in repositories no other awake project syncs."""
    # a project whose config no pass read yet still reads its own rows
    own = and_(Project.task_repo.is_(None), MirroredTask.project == Project.name)
    synced = exists().where(
        or_(func.lower(Project.task_repo) == func.lower(MirroredTask.repo), own),
        Project.name != ctx.project,
        Project.status == ProjectStatus.ACTIVE,
        not_(is_quiet()),
    )
    return and_(func.lower(MirroredTask.key).in_(named_by(ctx.project)), ~synced)


async def list_unannounced(ctx: SyncContext) -> set[str]:
    """Put them on the list and commit; return their repositories, lower-cased."""
    session, repo, state = ctx.session, func.lower(MirroredTask.repo), MirroredTask.state
    mine = repo.in_([each.lower() for each in ctx.repos])
    undecided = and_(MirroredTask.trust.is_(None), state == "open", labels_name(READY_LABEL))
    hidden = or_(MirroredTask.hidden_blocker.is_(True), MirroredTask.hidden_sub_issue.is_(True))
    again = and_(MirroredTask.minimal.is_(False), or_(undecided, hidden))
    moved = and_(MirroredTask.project == ctx.project, MirroredTask.minimal.is_(False))
    query = (
        select(MirroredTask.key, repo)
        .where(MirroredTask.repo.is_not(None), or_(state.is_(None), state != "closed"))
        .where(or_(and_(mine, or_(again, state.is_(None))), and_(not_(mine), or_(moved, _named(ctx)))))
    )
    found = (await session.execute(query)).all()
    await to_read.add(session, [key for key, _ in found])
    await session.commit()
    return {repo for _, repo in found}
