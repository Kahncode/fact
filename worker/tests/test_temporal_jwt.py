"""
A runner's Temporal JWT: issued by the API for a few seconds here, replaced before it expires, the workers polling on.

The test server checks no JWT, so the activity reads the one its worker's client carries when it runs and verifies it
against the API's JWKS, as Temporal's claim mapper would.
"""

import asyncio
import contextlib
import uuid
from datetime import timedelta

import httpx
import jwt
import pytest
from change_set_github import private_key
from fact.api.auth import pool_tokens
from fact.api.temporal_jwt import TemporalJwtSigner
from fact.worker.temporal_jwt import TemporalJwts, keep_fresh
from fastapi import FastAPI
from standard_env import OPTIONS
from temporal_env import time_skipping_env
from temporalio import activity, workflow
from temporalio.client import Client
from temporalio.common import RetryPolicy
from temporalio.contrib.pydantic import pydantic_data_converter
from temporalio.worker import UnsandboxedWorkflowRunner, Worker

LIFETIME = timedelta(seconds=3)
QUEUE = "runner-jwt-test"


@activity.defn(name="jwt_seen")
async def jwt_seen() -> str:
    """Return the JWT the worker's client sends right now: its poll and this completion carry it."""
    return activity.client().api_key or ""


@workflow.defn(name="calls-jwt-seen", sandboxed=False)
class CallsJwtSeen:
    @workflow.run
    async def run(self) -> str:
        return await workflow.execute_activity(
            "jwt_seen",
            result_type=str,
            start_to_close_timeout=timedelta(seconds=10),
            retry_policy=RetryPolicy(maximum_attempts=1),
        )


def _verify(token: str, signer: TemporalJwtSigner, jwks: dict) -> dict:
    (key,) = jwks["keys"]
    assert jwt.get_unverified_header(token)["kid"] == key["kid"] == signer.kid
    return jwt.decode(token, jwt.PyJWK(key).key, algorithms=["RS256"])


async def test_a_runner_keeps_polling_across_a_jwt_expiry(app: FastAPI, client: httpx.AsyncClient) -> None:
    signer = TemporalJwtSigner(private_key(), LIFETIME)
    app.state.temporal_jwt = signer
    jwks = (await client.get("/api/v1/temporal/jwks")).json()
    async with app.state.sessions() as session:
        token = (await pool_tokens.create(session, "_factory/docker", "pc")).token
    client.headers.update({"Authorization": f"Bearer {token}", "X-Fact-Machine-Id": "machine-1"})  # a runner's
    jwts = TemporalJwts(client, "http://test")
    first = await jwts.issue()
    env = await time_skipping_env()
    runner = await Client.connect(
        env.client.service_client.config.target_host,
        namespace=env.client.namespace,
        data_converter=pydantic_data_converter,
        api_key=first.token,
        tls=False,
    )
    refreshing = asyncio.get_running_loop().create_task(keep_fresh(runner, jwts, first))
    worker = Worker(
        runner,
        task_queue=QUEUE,
        workflows=[CallsJwtSeen],
        activities=[jwt_seen],
        workflow_runner=UnsandboxedWorkflowRunner(),
        **OPTIONS,
    )
    try:
        async with worker:
            await asyncio.sleep(LIFETIME.total_seconds() * 1.5)  # the first JWT has expired meanwhile
            seen = await runner.execute_workflow(CallsJwtSeen.run, id=f"jwt-{uuid.uuid4()}", task_queue=QUEUE)
    finally:
        refreshing.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await refreshing

    with pytest.raises(jwt.ExpiredSignatureError):
        _verify(first.token, signer, jwks)
    claims = _verify(seen, signer, jwks)  # unexpired now, signed by the published key
    assert claims["permissions"] == ["default:worker"]  # the factory's namespace: its pool's project is `_factory`
    assert claims["sub"] == "pool:_factory/docker"
