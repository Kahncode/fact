"""The commands a chat's menu shows: the last list a run reported for its project's home, per harness."""

from http import HTTPStatus

from httpx import AsyncClient

SKILL = {"name": "fact-diagnose", "description": "Diagnose a run", "argument_hint": "<run link>", "origin": "skill"}
COMPACT = {"name": "compact", "description": "Free up context", "argument_hint": "", "origin": "session"}


async def _report(client: AsyncClient, run_id: str, repository: str, commands: list[dict[str, str]]) -> int:
    body = {"repository": repository, "harness": "claude-code", "commands": commands}
    return (await client.put(f"/api/v1/runs/{run_id}/reported-commands", json=body)).status_code


async def test_a_report_replaces_the_last_list_of_its_repository_and_another_projects_is_refused(
    client: AsyncClient,
) -> None:
    body = {"workflow_id": "run-1", "project": "fact", "task_key": "fact:fact/plan-1", "workflow_type": "plan"}
    run = (await client.post("/api/v1/run-records", json=body)).json()
    assert (await client.get("/api/v1/projects/fact/commands")).json() == {"harness": None, "commands": []}

    assert await _report(client, run["id"], "Kahncode/fact", [SKILL, COMPACT]) == HTTPStatus.NO_CONTENT
    assert await _report(client, run["id"], "kahncode/FACT", [COMPACT]) == HTTPStatus.NO_CONTENT
    refused = await _report(client, run["id"], "Kahncode/remote", [SKILL])

    assert refused == HTTPStatus.UNPROCESSABLE_CONTENT  # not a repository of the run's project
    shown = (await client.get("/api/v1/projects/fact/commands")).json()
    assert shown == {"harness": "claude-code", "commands": [COMPACT]}
    other = (await client.get("/api/v1/projects/fact/commands", params={"harness": "pi"})).json()
    assert other["commands"] == []
