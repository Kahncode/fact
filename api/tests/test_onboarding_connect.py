"""
Onboarding's `connect` stage (`docs/spec/onboarding.md`, A runner is connected during onboarding), the API's side.

Before any config of the project is merged, Connect a runner makes its token for the pool onboarding connects (the
template's `default`, or the pool the home's own `.fact/project.yaml` names), and the pool's first heartbeat answers
the onboarding run's open `connect` gate with its machine id.
"""

from datetime import UTC, datetime
from http import HTTPStatus

import pytest
from fact.core.gates import GateAnswer, GateDecision
from fact.core.tasks import branch_name
from httpx import AsyncClient
from onboarding_env import HOME, KEY, NAME
from task_repo import PROJECT_YAML
from test_onboarding_choices import FakeTemporal, LabelledHome, ada, github, temporal  # noqa: F401 - fixtures

MACHINE = "pc-1"


async def _register(ada: AsyncClient) -> str:  # noqa: F811 - the fixture's client
    created = await ada.post("/api/v1/projects", json={"name": NAME, "home": HOME})
    assert created.status_code == HTTPStatus.CREATED, created.text
    return created.json()["run_id"]


async def _open_connect(client: AsyncClient, run_id: str) -> None:
    """Record the run's `connect` gate open, as the workflow's `record_gate_opened` does."""
    at = datetime(2026, 12, 10, tzinfo=UTC).isoformat()
    step = {"stage_id": "connect", "executor": "gate", "attempt": 1, "queued_at": at, "started_at": at}
    created = await client.post(f"/api/v1/runs/{run_id}/steps", json=step)
    assert created.status_code == HTTPStatus.CREATED, created.text
    body = {"status": "waiting", "outputs": {"gate_id": "connect-1", "stage": "connect", "details": {}}}
    patched = await client.patch(f"/api/v1/steps/{created.json()['id']}", json=body)
    assert patched.status_code == HTTPStatus.OK, patched.text


async def _heartbeat(client: AsyncClient, token: str, pool: str) -> None:
    headers = {"Authorization": f"Bearer {token}", "X-Fact-Machine-Id": MACHINE}
    body = {"machine_id": MACHINE, "pools": [{"pool": pool, "slots": 2, "free": 2}]}
    beat = await client.put("/api/v1/runner/heartbeat", json=body, headers=headers)
    assert beat.status_code == HTTPStatus.OK, beat.text


async def test_the_pools_first_heartbeat_answers_connect_with_its_machine_id(
    client: AsyncClient,
    ada: AsyncClient,  # noqa: F811 - the fixture
    temporal: FakeTemporal,  # noqa: F811 - the fixture
) -> None:
    run_id = await _register(ada)
    await _open_connect(client, run_id)

    other = await ada.post(f"/api/v1/pools/{NAME}/docker/tokens", json={"name": "my pc"})
    created = await ada.post(f"/api/v1/pools/{NAME}/default/tokens", json={"name": "my pc"})
    assert other.status_code == HTTPStatus.NOT_FOUND  # not the pool onboarding connects
    assert created.status_code == HTTPStatus.CREATED, created.text  # nothing of the project merged yet
    await _heartbeat(client, created.json()["token"], f"{NAME}/default")

    answer = GateAnswer(gate_id="connect-1", decision=GateDecision.APPROVE, data={"machine_id": MACHINE})
    assert temporal.answers == [answer]


@pytest.mark.usefixtures("temporal")
async def test_a_home_with_its_own_project_yaml_connects_the_pool_it_names(
    ada: AsyncClient,  # noqa: F811 - the fixture
    github: LabelledHome,  # noqa: F811 - the fixture
) -> None:
    github.project_yaml = PROJECT_YAML  # its pool `local`, which it keeps
    await _register(ada)

    template = await ada.post(f"/api/v1/pools/{NAME}/default/tokens", json={"name": "my pc"})
    own = await ada.post(f"/api/v1/pools/{NAME}/local/tokens", json={"name": "my pc"})

    assert template.status_code == HTTPStatus.NOT_FOUND
    assert own.status_code == HTTPStatus.CREATED, own.text
    assert own.json()["record"]["pool"] == f"{NAME}/local"


async def test_chat_on_an_onboarding_gate_runs_on_the_factorys_pool_as_its_run(
    client: AsyncClient,
    ada: AsyncClient,  # noqa: F811 - the fixture
    temporal: FakeTemporal,  # noqa: F811 - the fixture
) -> None:
    run_id = await _register(ada)
    await _open_connect(client, run_id)  # open because no runner of the project's pool joined yet

    opened = await ada.post(f"/api/v1/runs/{run_id}/gates/connect-1/chat")

    assert opened.status_code == HTTPStatus.CREATED, opened.text  # no `.fact/project.yaml` merged, no pool of its own
    onboarding, chat = temporal.started
    assert (chat.subject, chat.runner_pool) == (NAME, onboarding.runner_pool)
    assert {repo.branch for repo in chat.repos} == {branch_name(KEY)}  # the onboarding run's branch
