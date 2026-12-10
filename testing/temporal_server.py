"""
Start a Temporal test environment from the server binaries baked into fact's sandbox image, else by download.

Every test that starts a `WorkflowEnvironment` comes here, so a run's tests never depend on the network or the
container's clock to fetch a server (`.fact/sandboxes/python/Dockerfile` puts both binaries at `SERVERS_DIR`, at the
versions the locked temporalio downloads). Without them (a developer's machine, CI) temporalio downloads its default
version, as it always did.
"""

from collections.abc import Sequence
from pathlib import Path

from temporalio.converter import DataConverter
from temporalio.testing import WorkflowEnvironment

SERVERS_DIR = Path("/opt/temporal")
TEST_SERVER = SERVERS_DIR / "temporal-test-server"  # for `start_time_skipping`
DEV_SERVER = SERVERS_DIR / "temporal"  # the Temporal CLI, for `start_local`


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
