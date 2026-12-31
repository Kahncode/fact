"""A failed step's row says why (`outputs.error`), which its task's held card shows (docs/spec/ui-inbox.md)."""

from pathlib import Path
from typing import Any

import pytest
from fact.core.enums import StepExecutor, StepOutcome
from fact.worker.reporting import StepReporter
from httpx import AsyncClient


async def _outputs(client: AsyncClient, run_id: str) -> dict[str, Any]:
    (step,) = (await client.get(f"/api/v1/runs/{run_id}")).json()["steps"]
    return step["outputs"]


async def test_a_step_that_raises_records_the_exception_without_its_secrets(
    client: AsyncClient, run_id: str, tmp_path: Path
) -> None:
    async def failing() -> None:
        reporter = StepReporter("http://test", client, log_dir=tmp_path / "logs")
        async with reporter.step(run_id, "prepare", StepExecutor.SHELL, 1) as s:
            s.held = {"TOKEN": "s3cret-value-123456"}
            msg = "docker refused s3cret-value-123456"
            raise RuntimeError(msg)

    with pytest.raises(RuntimeError):
        await failing()

    error = (await _outputs(client, run_id))["error"]
    assert error.startswith("RuntimeError: docker refused ")
    assert "s3cret" not in error


@pytest.mark.parametrize(
    ("outcome", "outputs", "recorded"),
    [
        (StepOutcome.FAILED_ERROR, {"exit_code": 1}, {"exit_code": 1, "error": "why"}),
        (StepOutcome.FAILED_ERROR, {"error": "its own"}, {"error": "its own"}),
        (StepOutcome.FAILED_CHECKS, {}, {}),
    ],
)
async def test_a_failed_step_records_its_summary_as_its_error_on_its_row_alone(  # noqa: PLR0913, PLR0917
    client: AsyncClient,
    run_id: str,
    tmp_path: Path,
    outcome: StepOutcome,
    outputs: dict[str, Any],
    recorded: dict[str, Any],
) -> None:
    reporter = StepReporter("http://test", client, log_dir=tmp_path / "logs")
    async with reporter.step(run_id, "checks", StepExecutor.SHELL, 1) as s:
        s.finish(outcome, "why", outputs)

    assert await _outputs(client, run_id) == recorded
    assert s.result is not None
    assert s.result.outputs == outputs
