"""Where the `Standard` workflow tests find the workflow, and the test worker's options."""

import importlib
import sys
from datetime import timedelta
from types import ModuleType
from typing import Any

from fact.core.settings import REPO_ROOT

WORKFLOWS_DIR = REPO_ROOT / ".fact" / "workflows"
WORKFLOW_QUEUE = "wf-test"
RUNNER_QUEUE = "runner-local-test"  # the machine queue the fake workspace handle names
POOL_QUEUE = "runner-local"  # where a run's `prepare_workspace` goes: its pool's (`RunInput.runner_pool`, `local`)
PAST_CAP_QUEUE = "past-cap-local"  # where a light workspace's goes: its pool's past-cap queue
IDENTITY = "test-worker"  # a fixed worker identity instead of the host name
# Heartbeats reach the server at once, so an activity sees its cancellation without the 60 s default throttle
OPTIONS: dict[str, Any] = {"identity": IDENTITY, "max_heartbeat_throttle_interval": timedelta(milliseconds=50)}


def load_workflow_module(name: str) -> ModuleType:
    """Import `.fact/workflows/<name>.py` in the package `workflows`, so it can import its helpers relatively."""
    if str(WORKFLOWS_DIR.parent) not in sys.path:
        sys.path.insert(0, str(WORKFLOWS_DIR.parent))
    return importlib.import_module(f"workflows.{name}")


def load_standard() -> ModuleType:
    """Import `.fact/workflows/standard.py` by name, so the workflow sandbox can import it again."""
    return load_workflow_module("standard")
