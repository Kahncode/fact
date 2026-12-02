"""
The columns' names before `owner_qualified_names` renamed them, for the tests of migrations older than it.

Read from that migration's `RENAMES`, so a test that runs an older migration names a column as it was then.
"""

import importlib.util
from pathlib import Path

VERSIONS = Path(__file__).resolve().parents[1] / "migrations" / "versions"
MIGRATION = VERSIONS / "20261202_1200_f0b2d4e6a8c1_owner_qualified_names.py"


def _before() -> dict[tuple[str, str], str]:
    spec = importlib.util.spec_from_file_location("owner_qualified_names", MIGRATION)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return {(table, new): old for table, old, new, _ in module.RENAMES}


BEFORE = _before()
STEP_EXECUTOR = BEFORE["steps", "executor"]  # `steps.executor` before the rename
NOTIFICATION_TYPE = BEFORE["notifications", "notification_type"]  # `notifications.notification_type` before it
