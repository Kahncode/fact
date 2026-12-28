"""
Which worker deployment versions still need a worker, by the rules of `fact.core.version_drainage`.

`fact dev` asks Temporal itself, as the workers reach it (over TLS when the settings say so). A runner whose Temporal connection uses a JWT (`temporal.jwt`, a runner outside the cloud) asks the API instead
(`POST /api/v1/runner/versions-in-use`, `fact.api.routers.runner_versions`), with its credential: its JWT may not
count workflows, and reaches no namespace of a project it no longer serves. The
API answers for the projects of its pools; a version of any other is not needed (this runner
can no longer serve it), so a runner left with no pool needs none and does not ask. It asks in batches of `BATCH`, each given the time the API takes over it.

When the question cannot be answered (Temporal or the API down, a refusal, a version past its time), the answer is
`CannotTell`, with why: the supervisor then starts and stops no older generation.
"""

import asyncio
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

import httpx
from fact.core.api_paths import API_PREFIX
from fact.core.runner_auth import serves_a_pool
from fact.core.settings import Settings
from fact.core.settings_sections import TemporalSettings
from fact.core.temporal_namespaces import deployment_namespace
from fact.core.version_drainage import CANNOT_TELL, TIMEOUT_S, Version, answer_time_s, versions_needing_worker
from temporalio.client import Client
from temporalio.service import TLSConfig

VERSIONS_PATH = f"{API_PREFIX}/runner/versions-in-use"
BATCH = 32  # the route's `MAX_VERSIONS`


@dataclass(frozen=True)
class CannotTell:
    """The question could not be answered: no older generation is started or stopped."""

    reason: str


InUseAnswer = set[Version] | CannotTell


def in_namespace(base: Client, version: Version) -> Client:
    """Return a client of the namespace of `version`'s project, on `base`'s connection."""
    namespace = deployment_namespace(version[0])
    if namespace == base.namespace:
        return base
    config = base.config()  # a copy
    config["namespace"] = namespace
    return Client(**config)


def _tls(temporal: TemporalSettings) -> TLSConfig | bool:
    """Return the TLS the settings ask for, as the workers' (`fact.worker.client.tls_config`)."""
    if not temporal.tls:
        return False
    ca = None if temporal.ca_cert is None else Path(temporal.ca_cert).expanduser().read_bytes()
    return TLSConfig(server_root_ca_cert=ca, domain=temporal.server_name)


async def _in_use(settings: Settings, versions: Sequence[Version]) -> set[Version]:
    temporal = settings.temporal
    async with asyncio.timeout(TIMEOUT_S):
        base = await Client.connect(temporal.address, namespace=temporal.namespace, tls=_tls(temporal))

    async def client_of(version: Version) -> Client:
        return in_namespace(base, version)

    return await versions_needing_worker(client_of, versions)


def _asked_api(settings: Settings, versions: Sequence[Version], headers: Mapping[str, str]) -> set[Version]:
    """Ask the API, in batches, which of the versions need a worker."""
    found: set[Version] = set()
    timeout = answer_time_s(BATCH) + TIMEOUT_S  # the API's answer over a whole batch, and the way to it
    with httpx.Client(base_url=settings.api_url, headers=dict(headers), timeout=timeout) as http:
        for start in range(0, len(versions), BATCH):
            batch = [{"deployment": d, "build_id": b} for d, b in versions[start : start + BATCH]]
            response = http.post(VERSIONS_PATH, json={"versions": batch})
            response.raise_for_status()
            found |= {(v["deployment"], v["build_id"]) for v in response.json()["in_use"]}
    return found


def _why(exc: BaseException) -> str:
    if isinstance(exc, httpx.HTTPStatusError):
        return f"the API answered {exc.response.status_code}: {exc.response.text}"
    return f"{type(exc).__name__}: {exc}" if str(exc) else type(exc).__name__


def versions_in_use(
    settings: Settings, versions: Sequence[Version], *, headers: Mapping[str, str] | None = None
) -> InUseAnswer:
    """
    Return the versions that need a worker, or `CannotTell` with why.

    `headers`: the runner's credential (`fact.core.runner_auth.runner_headers`), which the API is asked with when the
    settings reach Temporal with a JWT.
    """
    if not versions:
        return set()
    try:
        if settings.temporal.jwt:
            headers = headers or {}
            return _asked_api(settings, list(versions), headers) if serves_a_pool(headers) else set()
        return asyncio.run(_in_use(settings, versions))
    except (*CANNOT_TELL, httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
        source = "the API" if settings.temporal.jwt else "Temporal"
        return CannotTell(f"cannot ask {source}: {_why(exc)}")
