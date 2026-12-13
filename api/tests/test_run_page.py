"""What the run page gets: its links, its PRs, the handoff note and what the run needs from a person."""

from http import HTTPStatus

from httpx import AsyncClient
from run_records_env import _make_run


async def test_the_run_page_gets_its_links_its_prs_and_the_handoff_note(client: AsyncClient) -> None:
    run = await _make_run(client, workflow_id="run-gh-12-1", task_key="gh:o/r#12")
    detail = (await client.get(f"/api/v1/runs/{run['id']}")).json()
    assert detail["task_url"] == "https://github.com/o/r/issues/12"
    assert detail["temporal_url"].endswith("/workflows/run-gh-12-1")
    assert detail["handoff_ref"] is None  # not ended: no note yet
    assert detail["prs"] == []

    pr = {"repo": "o/r", "number": 7, "url": "https://github.com/o/r/pull/7"}
    output = {"output_type": "change_set", "state": "open", "url": pr["url"], "data": {"prs": [pr]}}
    await client.put(f"/api/v1/runs/{run['id']}/outputs/change_set", json=output)
    note = f"runs/{run['id']}/handoff.md"
    assert (await client.put(f"/api/v1/artifacts/{note}", content=b"# Handoff")).status_code == HTTPStatus.NO_CONTENT

    detail = (await client.get(f"/api/v1/runs/{run['id']}")).json()
    assert detail["handoff_ref"] == note
    assert detail["prs"] == [{**pr, "state": "open", "merge_review": None}]


async def test_the_run_page_gets_what_the_run_needs_from_a_person(client: AsyncClient) -> None:
    run = await _make_run(client)
    assert (await client.get(f"/api/v1/runs/{run['id']}")).json()["needs"] is None
    for notification_type, key in (
        ("run_finished", "run_finished"),
        ("gate_waiting", "gate:needs_human-1"),
    ):  # one only informs
        body = {
            "run_id": run["id"],
            "notification_type": notification_type,
            "title": notification_type,
            "dedupe_key": f"{run['id']}:{key}",
        }
        assert (await client.post("/api/v1/notifications", json=body)).status_code == HTTPStatus.CREATED

    needs = (await client.get(f"/api/v1/runs/{run['id']}")).json()["needs"]

    assert (needs["notification_type"], needs["gate_id"]) == (
        "gate_waiting",
        "needs_human-1",
    )  # answered in place, by its id


async def test_an_internal_task_has_no_tracker_link(client: AsyncClient) -> None:
    run = await _make_run(client, task_key="fact:fact/nightly")
    assert (await client.get(f"/api/v1/runs/{run['id']}")).json()["task_url"] is None
