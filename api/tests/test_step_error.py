"""A failed step's `outputs.error` outlives the workflow writing its outputs again from a result without it."""

from httpx import AsyncClient


async def test_writing_a_failed_steps_outputs_again_keeps_its_error(client: AsyncClient) -> None:
    record = {"project": "fact", "task_key": "gh:o/r#12", "workflow_type": "standard", "workflow_id": "wf-1"}
    run_id = (await client.post("/api/v1/run-records", json=record)).json()["id"]
    step = {"stage_id": "implement", "executor": "agent", "attempt": 1}
    url = f"/api/v1/steps/{(await client.post(f'/api/v1/runs/{run_id}/steps', json=step)).json()['id']}"
    failed = {"status": "finished", "outcome": "failed_error", "outputs": {"error": "why"}}
    assert (await client.patch(url, json=failed)).status_code == 200  # noqa: PLR2004

    patched = await client.patch(url, json={"outputs": {"files": 2}})

    assert patched.json()["outputs"] == {"error": "why", "files": 2}
