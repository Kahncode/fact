"""A run's outputs: recorded by its steps, recorded again as they change, and shown with the run."""

from http import HTTPStatus

from httpx import AsyncClient

RUN = {"workflow_id": "wf-1", "project": "fact", "task_key": "M1-03", "workflow_type": "standard"}
PRS = [{"repo": "Kahncode/fact", "number": 3, "url": "https://github.com/Kahncode/fact/pull/3", "head_sha": "abc"}]


async def test_an_output_is_recorded_again_as_it_changes_and_shown_with_its_run(client: AsyncClient) -> None:
    run = (await client.post("/api/v1/run-records", json=RUN)).json()
    url = f"/api/v1/runs/{run['id']}/outputs/change_set"
    body = {"output_type": "change_set", "state": "open", "url": PRS[0]["url"], "data": {"prs": PRS}}
    assert (await client.put(url, json=body)).status_code == HTTPStatus.OK
    merged = await client.put(url, json={**body, "state": "merged"})

    assert merged.json()["state"] == "merged"
    (listed,) = (await client.get(f"/api/v1/runs/{run['id']}/outputs")).json()
    assert (listed["key"], listed["output_type"], listed["state"], listed["pushed"]) == (
        "change_set",
        "change_set",
        "merged",
        True,
    )
    assert listed["data"] == {"prs": PRS}
    assert [o["state"] for o in (await client.get(f"/api/v1/runs/{run['id']}")).json()["outputs"]] == ["merged"]
    assert [o["state"] for o in (await client.get("/api/v1/runs")).json()[0]["outputs"]] == ["merged"]
    proposal = {"output_type": "proposal", "data": {"create": [{"ref": "api", "title": "API"}]}}
    await client.put(f"/api/v1/runs/{run['id']}/outputs/proposal", json=proposal)
    read = await client.get(f"/api/v1/runs/{run['id']}/outputs/proposal")
    assert (read.json()["output_type"], read.json()["data"]) == ("proposal", proposal["data"])
    assert (await client.get(f"/api/v1/runs/{run['id']}/outputs/nope")).status_code == HTTPStatus.NOT_FOUND


async def test_a_change_set_naming_a_repository_outside_the_project_is_refused(client: AsyncClient) -> None:
    run = (await client.post("/api/v1/run-records", json=RUN)).json()
    outputs = f"/api/v1/runs/{run['id']}/outputs"
    prs = [*PRS, {**PRS[0], "repo": "Kahncode/remote"}]  # the home of another project

    body = {"output_type": "change_set", "state": "open", "data": {"prs": prs}}
    refused = await client.put(f"{outputs}/change_set", json=body)

    assert refused.status_code == HTTPStatus.FORBIDDEN
    assert (await client.get(outputs)).json() == []


async def test_an_output_of_an_unknown_run_or_output_type_is_refused(client: AsyncClient) -> None:
    missing = await client.put("/api/v1/runs/nope/outputs/change_set", json={"output_type": "change_set"})
    assert missing.status_code == HTTPStatus.NOT_FOUND
    run = (await client.post("/api/v1/run-records", json=RUN)).json()
    unknown = await client.put(f"/api/v1/runs/{run['id']}/outputs/x", json={"output_type": "nope"})
    assert unknown.status_code == HTTPStatus.UNPROCESSABLE_ENTITY
