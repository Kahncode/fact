"""The docs for agents are what `scripts/agent_docs.py` writes: every listed page, no dead link, every example passing."""

import subprocess
import sys
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "agent_docs.py"


def test_agent_docs_are_current_and_every_example_passes_fact_check() -> None:
    # a change to `fact.sdk` (a docstring, a signature), the API's routes, the authoring rules or a source without running
    # the script fails here; so does a page of `AgentPage` that does not exist, and an example the SDK now refuses
    command = [sys.executable, str(SCRIPT), "--check"]
    result = subprocess.run(command, capture_output=True, text=True, check=False)  # noqa: S603
    assert result.returncode == 0, result.stderr
