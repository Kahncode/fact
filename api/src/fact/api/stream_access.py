"""
Who hears what on `/stream` (`docs/spec/19-cloud.md`, Auth: the change stream is per subscription).

A person's topics go through `listed` (`fact.api.auth.access`): a `project:<name>` or `run:<id>` topic of a project
they may not read is not found (404), and one of a project they read but that is not theirs (a factory admin's by
link) is refused (403), except a public project's, which an anonymous visitor may follow too; `home` and
`notifications` carry only their own projects' hints (and a followed public one's), plus those about no project for
a factory admin (`Scope`). The service hears every hint its topics match; an anonymous visitor's one
public project is checked by the `stream()` policy, and its connections are counted (`AnonymousSlot`).
"""

from fact.api.auth.access import Action, Principal, Viewer, can, is_public, listed, listed_ids, lists_unaddressed
from fact.api.auth.resolvers import not_found
from fact.api.event_topics import EVERYTHING, Scope, Topic
from fact.core.models import Project, Run
from fastapi import HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession


async def scope_of(session: AsyncSession, viewer: Viewer, topics: list[Topic]) -> Scope:
    """Check a person's topics against `listed` and return what they may hear; everyone else's scope is every hint."""
    if viewer.principal is not Principal.USER:
        return EVERYTHING
    followed = {await _check_topic(session, viewer, t) for t in topics if t.topic_type in {"project", "run"}}
    ids = listed_ids(viewer) or frozenset()
    names = (await session.scalars(select(Project.name).where(Project.id.in_(ids)))).all() if ids else []
    return Scope(projects=frozenset(names) | followed, unaddressed=lists_unaddressed(viewer))


async def _check_topic(session: AsyncSession, viewer: Viewer, topic: Topic) -> str:
    """Return the name of the topic's project once the person may follow it; 404 or 403 otherwise."""
    if topic.topic_type == "project":
        project = await session.scalar(select(Project).where(Project.name == topic.value))
    else:
        run = await session.get(Run, topic.value)
        project = await session.get(Project, run.project_id) if run is not None else None
    if project is None or not can(viewer, project, Action.READ):
        raise not_found()
    if not listed(viewer, project) and not is_public(project):
        raise HTTPException(status.HTTP_403_FORBIDDEN, f"{topic.topic_type}:{topic.value} is not one of your projects")
    return project.name


class AnonymousSlot:
    """
    One anonymous `/stream` connection counted against `api.anonymous_stream_limit` until it is released, once.

    The count is a plain integer on the app's state (every request runs on the API's one event loop): a restart loses
    it with the connections it counted, so its loss changes nothing but the cap.
    """

    def __init__(self, request: Request) -> None:
        self.state = request.app.state
        if self.state.anonymous_streams >= self.state.settings.api.anonymous_stream_limit:
            raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Too many anonymous streams: try again later")
        self.state.anonymous_streams += 1
        self.held = True

    def release(self) -> None:
        if self.held:
            self.held = False
            self.state.anonymous_streams -= 1
