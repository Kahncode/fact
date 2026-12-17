"""
Start a Temporal test environment, and end its server with the test process.

Every test that starts a `WorkflowEnvironment` comes here. fact's sandbox image holds both server binaries at
`SERVERS_DIR` (`.fact/sandboxes/python/Dockerfile`), so a run's tests never depend on the network or the container's
clock to fetch one.

- `start_local`, the Temporal CLI's dev server: the image's, else the pinned one in `~/.fact/tools/` (`temporal_cli.py`), else
  the `temporal` on PATH. Without any it fails, saying how to install one: a test never downloads it nor skips.
- `start_time_skipping`, the Java test server: the image's, else the pinned one in `~/.fact/tools/` (`temporal_test_server.py`).
  Without either it fails, saying how to install it: temporalio never downloads its default one.

A server never outlives the test process, even one that is killed (`server_guard`).
"""

import shutil
from collections.abc import Sequence
from pathlib import Path

import server_guard
import temporal_cli
import temporal_test_server
from fact.core.release_download import tools_dir
from temporalio.converter import DataConverter
from temporalio.testing import WorkflowEnvironment

SERVERS_DIR = Path("/opt/temporal")
TEST_SERVER = temporal_test_server.PREINSTALLED  # for `start_time_skipping`
DEV_SERVER = temporal_cli.PREINSTALLED  # for `start_local`
TOOLS = tools_dir()


def dev_server() -> str:
    """Return the Temporal CLI to start; `RuntimeError` when none is installed."""
    for path in (DEV_SERVER, temporal_cli.installed_path(TOOLS)):
        if path.is_file():
            return str(path)
    if (on_path := shutil.which("temporal")) is not None:
        return on_path
    msg = (
        "the Temporal CLI is not installed for the tests, which never download it:"
        " run `uv run --no-project python -I scripts/install_tools.py` once"
    )
    raise RuntimeError(msg)


def test_server() -> str:
    """Return the time-skipping server to start; `RuntimeError` when none is installed."""
    for path in (TEST_SERVER, temporal_test_server.installed_path(TOOLS)):
        if path.is_file():
            return str(path)
    msg = (
        "Temporal's time-skipping test server is not installed for the tests, which never download it:"
        " run `uv run --no-project python -I scripts/install_tools.py` once"
    )
    raise RuntimeError(msg)


async def start_time_skipping(
    *, data_converter: DataConverter = DataConverter.default, identity: str | None = None
) -> WorkflowEnvironment:
    server = test_server()
    with server_guard.guarding_new_children():
        return await WorkflowEnvironment.start_time_skipping(
            data_converter=data_converter, identity=identity, test_server_existing_path=server
        )


async def start_local(
    *,
    data_converter: DataConverter = DataConverter.default,
    namespace: str = "default",
    dev_server_extra_args: Sequence[str] = (),
) -> WorkflowEnvironment:
    """Start a dev server holding `namespace`, which the environment's client is in."""
    cli = dev_server()
    with server_guard.guarding_new_children():
        return await WorkflowEnvironment.start_local(
            data_converter=data_converter,
            namespace=namespace,
            dev_server_existing_path=cli,
            dev_server_extra_args=list(dev_server_extra_args),
        )
