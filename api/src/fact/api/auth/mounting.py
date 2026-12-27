"""
Reading a route's policies from its dependency tree, and mounting a router once every route declares one.

`mount` refuses a router with a route that declares no policy, or two, as it refuses one with no class, and a `read`
policy on a method other than GET or HEAD.
"""

from collections.abc import Iterator

from fact.api.auth.access import Action
from fact.api.auth.guard import READ_METHODS, UnclassedRouteError, route_class
from fact.api.auth.policy import Policy
from fastapi import APIRouter, FastAPI
from fastapi.dependencies.models import Dependant
from fastapi.routing import APIRoute


def route_policies(dependant: Dependant) -> list[Policy]:
    """Every policy in a route's dependency tree (`APIRoute.dependant`), outermost first."""
    return list(_walk(dependant))


def _walk(dependant: Dependant) -> Iterator[Policy]:
    for sub in dependant.dependencies:
        if isinstance(sub.call, Policy):
            yield sub.call
        yield from _walk(sub)


def route_policy(route: APIRoute) -> Policy:
    """Return the one policy `route` declares; raise `UnclassedRouteError` otherwise."""
    policies = route_policies(route.dependant)
    if len(policies) != 1:
        msg = f"{sorted(route.methods or ())} {route.path} declares {len(policies)} policies, not one"
        raise UnclassedRouteError(msg)
    return policies[0]


def mount(app: FastAPI, router: APIRouter) -> None:
    """
    Include `router`, once each of its routes declares exactly one class and exactly one policy.

    A `read` policy (and the stream's, which an anonymous visitor passes) only on a GET or HEAD: a read never writes,
    and an anonymous visitor never passes anything else.
    """
    for route in router.routes:
        if not isinstance(route, APIRoute):
            msg = f"{route!r} is not an API route: it cannot declare an auth class"
            raise UnclassedRouteError(msg)
        route_class(route)
        policy = route_policy(route)
        if (policy.action is Action.READ or policy.admits_anonymous) and not (route.methods or set()) <= READ_METHODS:
            msg = f"{sorted(route.methods or ())} {route.path} declares {policy}, a read, on a method that is not GET or HEAD"
            raise UnclassedRouteError(msg)
    app.include_router(router)
