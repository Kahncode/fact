"""
Start a Temporal test environment from the server binaries baked into fact's sandbox image, else by download.

Every test that starts a `WorkflowEnvironment` comes here, so a run's tests never depend on the network or the
container's clock to fetch a server (`.fact/sandboxes/python/Dockerfile` puts both binaries at `SERVERS_DIR`, at the
versions the locked temporalio downloads). Without them (a developer's machine, CI) temporalio downloads its default
version, as it always did.
"""

import asyncio
from collections.abc import Sequence
from pathlib import Path

from temporalio.client import Client
from temporalio.converter import DataConverter
from temporalio.testing import WorkflowEnvironment

SERVERS_DIR = Path("/opt/temporal")
TEST_SERVER = SERVERS_DIR / "temporal-test-server"  # for `start_time_skipping`
DEV_SERVER = SERVERS_DIR / "temporal"  # the Temporal CLI, for `start_local`
LISTED_POLL = 0.02  # seconds between two listings while `listed` waits
LISTED_WAIT = 10.0  # seconds `listed` waits at most


def existing(binary: Path) -> str | None:
    """Return the binary's path when it is there, else None: temporalio then downloads its own."""
    return str(binary) if binary.is_file() else None


async def start_time_skipping(
    *, data_converter: DataConverter = DataConverter.default, identity: str | None = None
) -> WorkflowEnvironment:
    return await WorkflowEnvironment.start_time_skipping(
        data_converter=data_converter, identity=identity, test_server_existing_path=existing(TEST_SERVER)
    )


async def start_local(
    *,
    data_converter: DataConverter = DataConverter.default,
    dev_server_existing_path: str | None = None,
    dev_server_extra_args: Sequence[str] = (),
) -> WorkflowEnvironment:
    """Start a dev server: the CLI the caller names (a test that needs one on PATH), else the image's, else a download."""
    return await WorkflowEnvironment.start_local(
        data_converter=data_converter,
        dev_server_existing_path=dev_server_existing_path or existing(DEV_SERVER),
        dev_server_extra_args=list(dev_server_extra_args),
    )


async def listed(client: Client, workflow_ids: Sequence[str]) -> None:
    """
    Wait until Temporal's workflow listing shows each of the workflows: a dev server's visibility lags their start.

    Temporal writes a started workflow to its visibility store asynchronously, and offers no event for it: a listing
    right after `start_workflow` often misses it. Fails with `TimeoutError` after `LISTED_WAIT` seconds.
    """
    async with asyncio.timeout(LISTED_WAIT):
        while True:
            shown = {execution.id async for execution in client.list_workflows()}
            if shown.issuperset(workflow_ids):
                return
            await asyncio.sleep(LISTED_POLL)  # Temporal gives no event for visibility: list again
