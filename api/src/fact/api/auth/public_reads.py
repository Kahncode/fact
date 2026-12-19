"""
What a public project's reads need beyond `can` (`docs/spec/access.md`, Public projects).

`Cache-Control: no-store` on every response about one, and the change stream of one public project for an anonymous
visitor.
"""

from fact.api.auth.access import Action, Viewer, can, is_public
from fact.api.auth.guard import SIGNED_OUT, unauthorized
from fact.api.auth.resolvers import find_project, not_found
from fact.core.models import Project
from fastapi import Request

NO_STORE = "no_store"  # `request.state` flag: the response is about a public project (`NoStoreMiddleware`)
STREAM_TOPIC = "topic"  # the change stream's query parameter, `project:<name>` for an anonymous visitor
PROJECT_TOPIC = "project:"


def mark_no_store(request: Request, project: Project) -> None:
    """Mark the response `Cache-Control: no-store` when it is about a public project."""
    if is_public(project):
        setattr(request.state, NO_STORE, True)


async def stream_project(request: Request, viewer: Viewer) -> None:
    """
    Let an anonymous visitor follow one public project: exactly one topic, `project:<name>`, of a project it reads.

    Any other topic is 401 (not signed in); a private, internal or unknown project 404.
    """
    topics = request.query_params.getlist(STREAM_TOPIC)
    if len(topics) != 1 or not topics[0].startswith(PROJECT_TOPIC) or not topics[0].removeprefix(PROJECT_TOPIC):
        raise unauthorized(SIGNED_OUT)
    async with request.app.state.sessions() as session:
        found = await find_project(session, topics[0].removeprefix(PROJECT_TOPIC))
    if found is None or not can(viewer, found, Action.READ):
        raise not_found()
    request.state.project = found
    mark_no_store(request, found)
