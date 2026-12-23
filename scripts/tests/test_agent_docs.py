"""The docs for agents of this fact version are what `scripts/agent_docs.py` writes, and every example passes."""

import subprocess
import sys
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "agent_docs.py"


def test_agent_docs_are_current_and_every_example_passes_fact_check() -> None:
    # a change to `fact.sdk` (a docstring, a signature), the authoring rules or an example without running the script
    # fails here; so does an example the SDK now refuses
    command = [sys.executable, str(SCRIPT), "--check"]
    result = subprocess.run(command, capture_output=True, text=True, check=False)  # noqa: S603
    assert result.returncode == 0, result.stderr
