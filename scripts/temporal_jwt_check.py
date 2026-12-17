"""
Check a Temporal frontend's TLS and JWT authorizer the way a runner meets it.

The design is `docs/spec/connecting-a-runner.md` (How a runner connects, Temporal on Railway); the server is
`deploy/temporal/`.

The script signs its own test JWTs with a local RSA key, so it needs nothing from fact's API:

1. `uv run python scripts/temporal_jwt_check.py jwks` creates the key (`--key`, default
   `~/.fact-temporal-jwt-check.pem`) if missing and prints its JWKS. Put that JWKS where the server reads its keys (the
   `temporal` service's `TEMPORAL_JWKS` variable, `deploy/temporal/README.md`) and redeploy.
2. `uv run python scripts/temporal_jwt_check.py check --address temporal.sofact.dev:<port> --ca-cert <ca.pem>` then
   checks, on a task queue of its own:
   - a call without a JWT, and one with a JWT signed by another key, are refused;
   - a `<namespace>:worker` JWT completes an activity: a `<namespace>:write` client (standing in for the control
     worker) runs a workflow whose one activity a worker polling with the worker JWT runs;
   - the same worker JWT is refused when it polls a queue that is no runner's (`runner-*`, `past-cap-*`), and when it starts,
     signals or terminates a workflow;
   - a worker JWT of another namespace (`--other-namespace`, a project's `fact-<project>`, which need not exist) is
     refused polling a `runner-*` queue of `--namespace`: a runner reaches only its own projects' namespaces.
   It prints one line per check and exits 1 if any failed.

To try it on a PC, run the server with `DB=sqlite` (`deploy/temporal/README.md`, Trying it on a PC).
"""

import argparse
import asyncio
import json
import sys
import time
import uuid
from collections.abc import Awaitable, Callable
from datetime import timedelta
from pathlib import Path

import jwt
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from temporalio import activity, workflow
from temporalio.api.taskqueue.v1 import TaskQueue
from temporalio.api.workflowservice.v1 import PollActivityTaskQueueRequest
from temporalio.client import Client, TLSConfig, WorkflowHandle
from temporalio.service import RPCError, RPCStatusCode
from temporalio.worker import UnsandboxedWorkflowRunner, Worker

DEFAULT_KEY = Path.home() / ".fact-temporal-jwt-check.pem"
KEY_ID = "fact-temporal-jwt-check"
REFUSED = {RPCStatusCode.PERMISSION_DENIED, RPCStatusCode.UNAUTHENTICATED}
ACTIVITY_TIMEOUT = timedelta(seconds=30)


def load_key(path: Path) -> rsa.RSAPrivateKey:
    """Load the RSA key at `path`, creating it first if missing."""
    if not path.exists():
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        pem = key.private_bytes(
            serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
        )
        path.write_bytes(pem)
        path.chmod(0o600)
    key = serialization.load_pem_private_key(path.read_bytes(), password=None)
    if not isinstance(key, rsa.RSAPrivateKey):
        msg = f"{path} is not an RSA private key"
        raise TypeError(msg)
    return key


def jwks(key: rsa.RSAPrivateKey) -> dict:
    """Publish `key`'s public half under `KEY_ID`, as Temporal's JWT key provider reads a JWKS."""
    public = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(key.public_key()))
    return {"keys": [{**public, "kid": KEY_ID, "use": "sig", "alg": "RS256"}]}


def token(key: rsa.RSAPrivateKey, permissions: list[str], ttl: int = 3600) -> str:
    """Sign a JWT carrying `permissions` in the claim Temporal's default claim mapper reads."""
    now = int(time.time())
    claims = {"sub": "temporal-jwt-check", "permissions": permissions, "iat": now, "exp": now + ttl}
    return jwt.encode(claims, key, algorithm="RS256", headers={"kid": KEY_ID})


@activity.defn(name="temporal_jwt_check_activity")
async def check_activity(text: str) -> str:
    return f"ran {text}"


@workflow.defn(name="temporal_jwt_check")
class CheckWorkflow:
    """Runs `check_activity` on the runner queue it is given, or with no queue waits until terminated."""

    @workflow.run
    async def run(self, runner_queue: str | None) -> str:
        if runner_queue is None:
            await workflow.wait_condition(lambda: False)
        return await workflow.execute_activity(
            check_activity, "on the runner", task_queue=runner_queue, start_to_close_timeout=ACTIVITY_TIMEOUT
        )


class Checker:
    def __init__(self, args: argparse.Namespace) -> None:
        self.args = args
        self.key = load_key(args.key)
        self.queue = f"temporal-jwt-check-{uuid.uuid4().hex[:8]}"
        self.failures = 0

    async def connect(self, permissions: list[str] | None, key: rsa.RSAPrivateKey | None = None) -> Client:
        tls = TLSConfig(server_root_ca_cert=self.args.ca_cert.read_bytes() if self.args.ca_cert else None)
        if self.args.server_name:
            tls = TLSConfig(server_root_ca_cert=tls.server_root_ca_cert, domain=self.args.server_name)
        api_key = None if permissions is None else token(key or self.key, permissions)
        return await Client.connect(self.args.address, namespace=self.args.namespace, tls=tls, api_key=api_key)

    def report(self, what: str, *, ok: bool, detail: str = "") -> None:
        print(f"{'PASS' if ok else 'FAIL'}  {what}{f'  ({detail})' if detail else ''}")
        self.failures += not ok

    async def expect_refused(self, what: str, call: Callable[[], Awaitable[object]]) -> None:
        try:
            await call()
        except RPCError as exc:
            self.report(what, ok=exc.status in REFUSED, detail=f"{exc.status.name}: {exc.message}")
        except RuntimeError as exc:  # refused while connecting: the SDK's first call, `GetSystemInfo`
            refused = any(code in str(exc) for code in ("PermissionDenied", "Unauthenticated"))
            self.report(what, ok=refused, detail=str(exc).split(", details")[0])
        else:
            self.report(what, ok=False, detail="it was allowed")

    def start(self, client: Client, runner_queue: str | None) -> Awaitable[WorkflowHandle]:
        workflow_id = f"{self.queue}-{uuid.uuid4().hex[:8]}"
        return client.start_workflow(CheckWorkflow.run, runner_queue, id=workflow_id, task_queue=self.queue)

    async def run(self) -> int:
        ns = self.args.namespace
        await self.expect_refused("no JWT: refused", self.anonymous_call)
        other_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        await self.expect_refused("JWT signed by an unknown key: refused", lambda: self.forged_call(other_key))
        writer = await self.connect([f"{ns}:write"])
        runner = await self.connect([f"{ns}:worker"])
        await self.activity_through_worker_jwt(writer, runner)
        await self.expect_refused("worker JWT: poll a queue that is no runner's: refused", lambda: self.poll(runner))
        stranger = await self.connect([f"{self.args.other_namespace}:worker"])
        await self.expect_refused(
            "worker JWT of another namespace: poll a runner-* queue: refused",
            lambda: self.poll(stranger, f"runner-{self.queue}"),
        )
        await self.expect_refused("worker JWT: start a workflow: refused", lambda: self.start(runner, None))
        waiting = await self.start(writer, None)
        try:
            other = runner.get_workflow_handle(waiting.id)
            await self.expect_refused("worker JWT: signal a workflow: refused", lambda: other.signal("anything"))
            await self.expect_refused("worker JWT: terminate a workflow: refused", lambda: other.terminate("check"))
        finally:
            await waiting.terminate("temporal_jwt_check done")
        return 1 if self.failures else 0

    async def poll(self, client: Client, queue: str | None = None) -> None:
        name = queue or self.queue
        request = PollActivityTaskQueueRequest(namespace=self.args.namespace, task_queue=TaskQueue(name=name))
        await client.workflow_service.poll_activity_task_queue(request, timeout=timedelta(seconds=5))

    async def anonymous_call(self) -> None:
        client = await self.connect(None)
        await self.start(client, None)

    async def forged_call(self, other_key: rsa.RSAPrivateKey) -> None:
        client = await self.connect([f"{self.args.namespace}:admin"], other_key)
        await self.start(client, None)

    async def activity_through_worker_jwt(self, writer: Client, runner: Client) -> None:
        what = "worker JWT: activity completed"
        runner_queue = f"runner-{self.queue}"  # the only queues a worker JWT may poll
        control = Worker(
            writer, task_queue=self.queue, workflows=[CheckWorkflow], workflow_runner=UnsandboxedWorkflowRunner()
        )
        activities = Worker(runner, task_queue=runner_queue, activities=[check_activity])
        try:
            async with control, activities:
                handle = await self.start(writer, runner_queue)
                try:
                    result = await asyncio.wait_for(handle.result(), timeout=ACTIVITY_TIMEOUT.total_seconds() + 15)
                except TimeoutError:
                    await handle.terminate("the activity did not run")
                    self.report(what, ok=False, detail="timed out: was the worker JWT refused its polls?")
                else:
                    self.report(what, ok=result == "ran on the runner", detail=result)
        except Exception as exc:  # noqa: BLE001 - a worker refused at start (namespace check, first poll) is a FAIL
            self.report(what, ok=False, detail=f"a worker failed: {str(exc).split(', details')[0]}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="temporal_jwt_check", description=__doc__.split("\n\n")[0])
    parser.add_argument("--key", type=Path, default=DEFAULT_KEY, help=f"the signing key (default {DEFAULT_KEY})")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("jwks", help="create the key if missing and print its JWKS")
    check = commands.add_parser("check", help="run the checks against a Temporal frontend")
    check.add_argument("--address", required=True, help="host:port of the frontend, such as temporal.sofact.dev:12345")
    check.add_argument("--namespace", default="default")
    check.add_argument(
        "--other-namespace",
        default="fact-temporal-jwt-check",
        help="the namespace a stranger's worker JWT names, refused on --namespace (default fact-temporal-jwt-check)",
    )
    check.add_argument("--ca-cert", type=Path, help="the CA certificate to trust (default: the system's roots)")
    check.add_argument("--server-name", help="the name the certificate must carry (default: the address's host)")
    args = parser.parse_args(argv)
    if args.command == "jwks":
        print(json.dumps(jwks(load_key(args.key)), separators=(",", ":")))
        return 0
    return asyncio.run(Checker(args).run())


if __name__ == "__main__":
    sys.exit(main())
