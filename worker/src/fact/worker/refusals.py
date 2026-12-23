"""
Notify refused project versions (`notify_refused`), and take them out of the inbox once what refused them passes.

Each refusal sends one `error` notification carrying its typed `refusal` (`fact.core.refusals`: its class, the worker,
machine and pool, the home SHA, the sandbox, the file and line), titled by whose problem it is:

- `project` and `access`: addressed to the project, keyed `version_refused:<project>:...`. The worker is the only one
  that knows when the project's next version loads and is made current, so it resolves them then, through
  `POST /runner/refusals/resolve` with the project, best effort: a failure only leaves them in the inbox until the next
  load. They are matched by key, not by the notification's project.
- `factory` and `machine` (factory problems): addressed to the factory, with no project, keyed by where and why
  (`machine_refused:runner:<machine id>:<cause>`, `factory_refused:<cause>:<subject>`),
  so a runner without Docker is one notification however many projects it refuses. The worker that sent one
  resolves it (`resolve_key`) at its next check of that cause that passes (`fact.worker.config_versions`): through
  `POST /runner/notifications/resolve` for its own machine, and `POST /runner/refusals/resolve` for a `factory` refusal of a project of its pools (also resolved with
  the project's version refusals once a version of it is made current). A process's memory of what it sent dies
  with it, so after its first config round a worker resolves those a previous one sent that nothing fails on now
  (`sweep_runner`).
"""

import hashlib
from collections.abc import Collection
from dataclasses import dataclass

import httpx
from fact.core.logging import get_logger
from fact.core.pools import pool_owner
from fact.core.refusals import (
    FACTORY_REFUSED,
    VERSION_REFUSED,
    Refusal,
    RefusalClass,
    factory_key,
    machine_key,
)
from fact.core.version import VERSION
from fact.worker.load_errors import BASE, DOCKER, FILESYSTEM, GIT, LOAD, SECRET, Refused

log = get_logger(__name__)

TITLE_MAX = 300
NOTIFY = "/api/v1/runner/notifications"
MACHINE_PROBLEMS = {
    DOCKER: "Docker is not available",
    GIT: "git cannot reach a project's home",
    FILESYSTEM: "a disk or file-system error",
    LOAD: "a project version cannot be loaded",
    SECRET: "a secret a harness needs is missing from its environment",  # pragma: allowlist secret
}


@dataclass(frozen=True)
class Who:
    """The runner refusing: its machine id and the pools it serves, read live."""

    machine_id: str
    pools: Collection[str] = ()  # the runner's own, which it changes as pools are joined and left

    def pool_of(self, item: Refused) -> str | None:
        """Return the pool the refusal concerns: the one it names, else its project's here, else the runner's only one."""
        if item.pool is not None:
            return item.pool
        own = next((p for p in self.pools if item.project is not None and pool_owner(p) == item.project), None)
        return own or (next(iter(self.pools)) if len(self.pools) == 1 else None)


def refusal_key(item: Refused, who: Who) -> str:
    """
    Key a refusal: a factory problem by where and why, any other by its version.

    Not by its message: a failed build's output differs at every attempt.
    """
    if item.refusal_class == RefusalClass.MACHINE:
        return machine_key(who.machine_id, item.cause or LOAD)
    if item.refusal_class == RefusalClass.FACTORY:
        return factory_key(item.cause, item.subject or item.project or "")
    if item.home_sha is None:  # refused before its SHA was known (the home out of reach)
        if item.refusal_class == RefusalClass.ACCESS:
            return f"{VERSION_REFUSED}{item.project}:access"
        return f"{VERSION_REFUSED}{item.project}:{hashlib.sha256(item.error.encode()).hexdigest()[:16]}"
    return f"{VERSION_REFUSED}{item.project}:{item.home_sha}:{item.sandbox or ''}"


def _factory_title(item: Refused) -> str:
    if item.cause == "fact_version":
        return f"Project {item.project} needs fact `{item.subject}`: this factory runs {VERSION}"
    if item.cause == "shared_home":
        return f"Two projects share the home `{item.subject}`"
    return f"The factory cannot serve project {item.project}"


def _title(item: Refused, who: Who) -> str:
    """Name the machine or setting for a factory problem, the project otherwise."""
    if item.refusal_class == RefusalClass.MACHINE:
        problem = MACHINE_PROBLEMS.get(item.cause, MACHINE_PROBLEMS[LOAD])
        pool = who.pool_of(item)
        return f"Runner `{who.machine_id}`" + (f" (pool `{pool}`)" if pool else "") + f": {problem}"
    if item.refusal_class == RefusalClass.FACTORY:
        return _factory_title(item)
    if item.refusal_class == RefusalClass.ACCESS:
        what = "base" if item.cause == BASE else "home"  # `extends`: the base it is laid over
        return f"Project {item.project}: GitHub refuses the factory its {what}"
    return f"Project {item.project}: the worker refused its version"


def refusal_of(item: Refused, who: Who) -> Refusal:
    return Refusal(
        refusal_class=item.refusal_class,
        machine_id=who.machine_id,
        pool=who.pool_of(item),
        home_sha=item.home_sha,
        sandbox=item.sandbox,
        file=item.file,
        line=item.line,
        project=item.project if item.refusal_class == RefusalClass.FACTORY else None,
    )


async def notify_refused(http: httpx.AsyncClient, api_url: str, refused: list[Refused], who: Who) -> None:
    """
    Best effort: one `error` notification per refused version (and sandbox), or factory problem.

    `POST /runner/notifications` takes it with the runner's pool token for a project of its pool, or with no project for
    its own machine.
    """
    for item in refused:
        factory_problem = item.refusal_class in (RefusalClass.FACTORY, RefusalClass.MACHINE)
        body = {
            "project": None if factory_problem else item.project,
            "title": _title(item, who)[:TITLE_MAX],
            "body": item.error,
            "dedupe_key": refusal_key(item, who),
            "refusal": refusal_of(item, who).model_dump(mode="json"),
        }
        try:
            response = await http.post(api_url.rstrip("/") + NOTIFY, json=body)
            response.raise_for_status()
        except httpx.HTTPError as exc:
            log.warning("refusal_not_notified", project=item.project, error=str(exc))


RESOLVE = "/api/v1/runner/refusals/resolve"  # its pools' projects' version refusals only, by key or by project


async def _resolve(http: httpx.AsyncClient, api_url: str, body: dict[str, str]) -> None:
    (await http.post(api_url.rstrip("/") + RESOLVE, json=body)).raise_for_status()


async def resolve_refusals(http: httpx.AsyncClient, api_url: str, project: str) -> None:
    """Resolve every open refusal of `project` (`version_refused:<project>:`): a version of it now loads."""
    try:
        await _resolve(http, api_url, {"project": project})
    except httpx.HTTPError as exc:
        log.warning("refusals_not_resolved", project=project, error=str(exc))


async def resolve_key(http: httpx.AsyncClient, api_url: str, key: str) -> None:
    """Resolve the open refusal keyed `key`: what refused it passes now. Best effort: a failure is logged."""
    try:
        if not key.startswith((VERSION_REFUSED, FACTORY_REFUSED)):  # its own machine's
            url = api_url.rstrip("/") + "/api/v1/runner/notifications/resolve"
            (await http.post(url, json={"dedupe_key": key})).raise_for_status()
        else:
            await _resolve(http, api_url, {"dedupe_key": key})
    except httpx.HTTPError as exc:
        log.warning("refusal_not_resolved", key=key, error=str(exc))


async def sweep_runner(http: httpx.AsyncClient, api_url: str, who: Who, failing: set[str]) -> None:
    """
    Resolve the runner's own `machine` refusals but those still `failing`, by key (it cannot list notifications).

    Docker's is `fact.worker.docker_watch`'s: resolved at its first `docker info` that passes.
    """
    url = api_url.rstrip("/") + "/api/v1/runner/notifications/resolve"
    for cause in (GIT, FILESYSTEM, LOAD, SECRET):
        key = machine_key(who.machine_id, cause)
        if key not in failing:
            (await http.post(url, json={"dedupe_key": key})).raise_for_status()
