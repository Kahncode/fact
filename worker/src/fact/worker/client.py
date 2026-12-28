"""The worker's clients: Temporal, and the HTTP client every call to the factory API goes through."""

from collections.abc import Awaitable, Callable
from pathlib import Path

import httpx
from fact.core.http_retry import WORKER_POLICY, AsyncRetryTransport
from fact.core.local_auth import auth_headers
from fact.core.request_ids import forward_request_id
from fact.core.settings import Settings
from fact.core.settings_sections import TemporalSettings
from temporalio.client import Client
from temporalio.contrib.pydantic import pydantic_data_converter
from temporalio.service import TLSConfig


def tls_config(temporal: TemporalSettings) -> TLSConfig | bool:
    """Return the TLS the settings ask for: off, or on trusting only `ca_cert` (fact's CA) when given."""
    if not temporal.tls:
        return False
    ca = Path(temporal.ca_cert).expanduser().read_bytes() if temporal.ca_cert is not None else None
    return TLSConfig(server_root_ca_cert=ca, domain=temporal.server_name)


async def connect(settings: Settings, api_key: str | None = None, namespace: str | None = None) -> Client:
    """
    Connect using the address, TLS and namespace from settings, with the Pydantic data converter.

    `api_key`: a Temporal JWT, sent as a Bearer token on every call (a runner's, `fact.worker.temporal_jwt`).
    `namespace`: the client's namespace, the factory's (`temporal.namespace`) by default; the clients of the other
    namespaces share its connection (`fact.worker.namespaces.TemporalClients`).
    """
    return await Client.connect(
        settings.temporal.address,
        namespace=namespace or settings.temporal.namespace,
        data_converter=pydantic_data_converter,
        tls=tls_config(settings.temporal),
        api_key=api_key,
    )


def api_http(
    settings: Settings,
    timeout_s: float,
    headers: dict[str, str] | None = None,
    *,
    heard: Callable[[httpx.Response], Awaitable[None]] | None = None,
) -> httpx.AsyncClient:
    """
    HTTP client for the factory API: retries connection errors and 502/503/504 while the API restarts.

    Every call carries the worker's credential: `headers` (a runner's, `fact.core.runner_auth.runner_headers`), else
    the factory's own, locally `fact dev`'s token (`fact.core.local_auth`), and the bound request id. `heard` is
    called with each answer.
    """
    headers = auth_headers(settings) if headers is None else headers
    return httpx.AsyncClient(
        timeout=timeout_s,
        headers=headers,
        transport=AsyncRetryTransport(WORKER_POLICY),
        event_hooks={"request": [forward_request_id(settings.api_url)], "response": [heard] if heard else []},
    )
