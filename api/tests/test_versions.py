"""`GET /versions`: generations newest first with their workers, versions, open runs, and the pins no generation uses."""

import json
from collections.abc import Sequence
from http import HTTPStatus

import psutil
from fact.api.versions import Version, VersionState
from fact.core import generations
from fact.core.generations import Generation
from fact.core.settings import Settings
from fastapi import FastAPI
from httpx import AsyncClient

OLD, NEW, STRAY = "a" * 40, "b" * 40, "c" * 40
HOME = "d" * 40
CONFIG = "e" * 40  # the git tree hash of its `.fact/`: the build id part
BUILTIN = "9" * 40  # the tree hash of `builtin/.fact`
OLD_GEN = Generation(
    id=f"1-{OLD[:12]}", factory=OLD, projects={"fact": HOME}, configs={"fact": CONFIG}, builtins={"fact": BUILTIN}
)
NEW_GEN = Generation(id=f"2-{NEW[:12]}", factory=NEW, projects={"fact": HOME}, configs={"fact": CONFIG})


def _setup_disk(settings: Settings) -> None:
    directory = generations.generations_dir(settings.data_dir)
    for generation in (OLD_GEN, NEW_GEN):
        generations.write(directory, generation)
        (settings.pinned_dir / "factory" / generation.factory).mkdir(parents=True)
    (settings.pinned_dir / "factory" / STRAY).mkdir()
    (settings.pinned_dir / "factory" / f".trash-{STRAY}").mkdir()  # not a pin
    (settings.pinned_dir / "projects" / "fact" / HOME).mkdir(parents=True)
    (settings.pinned_dir / "current").write_text(f"{NEW}\n", encoding="utf-8")
    me = psutil.Process()  # the old generation's workers, alive; the new one's records name a dead start time
    run = settings.data_dir / "run"
    for generation, started in ((OLD_GEN, me.create_time()), (NEW_GEN, me.create_time() - 100)):
        for role in ("control", "runner"):
            name = f"worker-{generation.id}-{role}"
            record = {"role": name, "build": generation.factory, "pid": me.pid, "started": started}
            record |= {"port": None, "command": ["python"]}
            (run / f"{name}.json").write_text(json.dumps(record), encoding="utf-8")


async def _open_run(client: AsyncClient, workflow_id: str, version: str, status: str) -> None:
    body = {"workflow_id": workflow_id, "project": "fact", "task_key": "M1-03", "workflow_type": "standard"}
    run = (await client.post("/api/v1/run-records", json=body | {"worker_version": version})).json()
    response = await client.patch(f"/api/v1/runs/{run['id']}", json={"status": status})
    assert response.status_code == HTTPStatus.OK


async def test_versions_lists_generations_workers_drainage_open_runs_and_stray_pins(
    app: FastAPI, client: AsyncClient, settings: Settings
) -> None:
    _setup_disk(settings)
    old_version, new_version = f"{OLD[:12]}+{CONFIG}", f"{NEW[:12]}+{CONFIG}"
    old_builtin = f"{OLD[:12]}+{BUILTIN}"
    await _open_run(client, "run-1", old_version, "waiting")
    await _open_run(client, "run-2", old_version, "finished")
    asked: list[Version] = []

    async def drainage(versions: Sequence[Version]) -> dict[Version, VersionState]:
        asked.extend(versions)
        return {
            ("wf-fact", old_version): VersionState.DRAINING,
            ("builtin-fact", old_builtin): VersionState.DRAINED,
            ("wf-fact", new_version): VersionState.CURRENT,
        }

    app.state.drainage = drainage
    body = (await client.get("/api/v1/versions")).json()

    assert body["current_pin"] == NEW
    assert body["temporal_error"] is None
    new, old = body["generations"]
    assert (new["id"], new["current"], new["worker_running"], new["open_runs"]) == (NEW_GEN.id, True, False, 0)
    assert new["projects"][0]["state"] == "current"
    assert (old["id"], old["current"], old["worker_running"], old["open_runs"]) == (OLD_GEN.id, False, True, 1)
    assert old["worker_pid"] == psutil.Process().pid
    assert old["workers"] == [
        {"name": f"worker-{OLD_GEN.id}-{role}", "role": role, "running": True, "pid": psutil.Process().pid}
        for role in ("control", "runner")
    ]
    assert [w["running"] for w in new["workers"]] == [False, False]
    assert [(p["project"], p["home_sha"], p["version_id"], p["built_in"], p["state"]) for p in old["projects"]] == [
        ("fact", HOME, old_version, False, "draining"),
        ("fact", OLD, old_builtin, True, "drained"),  # fact's built-in workflows served for it, a deployment apart
    ]
    assert [p["open_runs"] for p in old["projects"]] == [1, 0]
    assert body["unused_pins"] == [{"path": f"pinned/factory/{STRAY}", "sha": STRAY, "project": None}]

    async def down(_versions: Sequence[Version]) -> dict[Version, VersionState]:
        msg = "connection refused"
        raise RuntimeError(msg)

    app.state.drainage = down
    body = (await client.get("/api/v1/versions")).json()
    assert "connection refused" in body["temporal_error"]
    assert [g["projects"][0]["state"] for g in body["generations"]] == [None, None]


async def test_versions_with_nothing_pinned(client: AsyncClient) -> None:
    body = (await client.get("/api/v1/versions")).json()
    assert body == {"current_pin": None, "generations": [], "unused_pins": [], "temporal_error": None}
