"""A runner that does not run the project yet, or could not get it running, as its heartbeat says (`serving_state`)."""

from httpx import AsyncClient

PROBLEMS = "/api/v1/projects/fact/problems"


async def _heartbeat(client: AsyncClient, hold: str, state: str) -> None:
    made = await client.post("/api/v1/pools/fact/docker/tokens", json={"name": "m1"})
    runner = {"Authorization": f"Bearer {made.json()['token']}", "X-Fact-Machine-Id": "m1"}
    pools = [{"pool": "fact/docker", "slots": 2, "free": 2, "hold": hold, "serving_state": state}]
    body = {"machine_id": "m1", "pools": pools}
    (await client.put("/api/v1/runner/heartbeat", json=body, headers=runner)).raise_for_status()


async def test_a_runner_loading_the_project_is_no_problem_and_one_whose_load_failed_says_why(
    client: AsyncClient,
) -> None:
    await _heartbeat(client, "still getting the fact project ready", "loading")

    assert (await client.get(PROBLEMS)).json() == []
    (runner,) = [c for pool in (await client.get("/api/v1/pools/fact")).json() for c in pool["connections"]]
    assert (runner["serving_state"], runner["free"]) == ("loading", 0)

    await _heartbeat(client, "it could not get the fact project running: no space left", "failed")

    (problem,) = (await client.get(PROBLEMS)).json()
    assert (problem["case"], problem["severity"]) == ("runner_problem", "error")
    assert "no space left" in problem["title"]
