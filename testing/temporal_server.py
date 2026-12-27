"""
Start a Temporal test environment.

Every test that starts a `WorkflowEnvironment` comes here. fact's sandbox image holds both server binaries at
`SERVERS_DIR` (`.fact/sandboxes/python/Dockerfile`), so a run's tests never depend on the network or the container's
clock to fetch one.

- `start_local`, the Temporal CLI's dev server: the image's, else the pinned one in `~/.fact/tools/` (`fact.core.temporal_cli`), else
  the `temporal` on PATH. Without any it fails, saying how to install one: a test never downloads it nor skips.
- `start_time_skipping`, the Java test server: the image's, else the pinned one in `~/.fact/tools/` (`temporal_test_server.py`).
  Without either it fails, saying how to install it: temporalio never downloads its default one.

The test that starts a server shuts it down. On Windows it also ends with a test process that is killed (the job in the
root `conftest.py`); elsewhere a test process killed outright (`kill -9`) leaves it running, on a port of its own.
"""

import shutil
from collections.abc import Sequence
from datetime import timedelta
from pathlib import Path

import temporal_test_server
from fact.core import temporal_cli
from fact.core.release_download import tools_dir
from temporalio.converter import DataConverter
from temporalio.testing import WorkflowEnvironment

SERVERS_DIR = Path("/opt/temporal")
TEST_SERVER = temporal_test_server.PREINSTALLED  # for `start_time_skipping`
DEV_SERVER = temporal_cli.PREINSTALLED  # for `start_local`
TOOLS = tools_dir()
# temporalio's default is 5 s, which a server outlasts when the other test processes hold CI's 2 CPUs; under pytest's 60 s
STARTUP_TIMEOUT = timedelta(seconds=45)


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
    return await WorkflowEnvironment.start_time_skipping(
        data_converter=data_converter,
        identity=identity,
        test_server_existing_path=test_server(),
        test_server_startup_timeout=STARTUP_TIMEOUT,
    )


async def start_local(
    *,
    data_converter: DataConverter = DataConverter.default,
    namespace: str = "default",
    dev_server_extra_args: Sequence[str] = (),
) -> WorkflowEnvironment:
    """Start a dev server holding `namespace`, which the environment's client is in."""
    return await WorkflowEnvironment.start_local(
        data_converter=data_converter,
        namespace=namespace,
        dev_server_existing_path=dev_server(),
        dev_server_extra_args=list(dev_server_extra_args),
        dev_server_startup_timeout=STARTUP_TIMEOUT,
    )
