"""A runner's heartbeat says, per pool, the runs holding its slots, its fact version and how its harnesses sign in."""

import json
from pathlib import Path

import httpx
import pytest
from fact.core.runner_home import DATA_DIR_VAR, pool_env_file
from fact.core.settings import CONFIG_VAR, reset_settings
from fact.core.version import VERSION
from fact.worker.capacity import Advertiser
from fact.worker.loader import ProjectWorkflows
from fact.worker.machine_slots import MachineSlots
from fact.worker.secrets import sign_ins_held
from fact.worker.slots import Slots
from fact.worker.version_workers import Machine, VersionWorkers
from script_workflows import SCRIPT_SECRET, ReadsWithASecret

POOL = "acme/docker"


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Return a runner home with no sign-in, on a machine whose environment has none."""
    folder = tmp_path / "home é"
    folder.mkdir()
    (folder / "fact.yaml").write_text("runner: {}\n", encoding="utf-8")
    monkeypatch.setenv(DATA_DIR_VAR, str(folder))
    monkeypatch.setenv(CONFIG_VAR, str(folder / "fact.yaml"))
    for name in ("CLAUDE_CODE_OAUTH_TOKEN", "ANTHROPIC_API_KEY", "CODEX_API_KEY", "OPENROUTER_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    reset_settings()
    return folder


async def test_each_pool_carries_its_held_runs_the_version_and_how_its_harnesses_sign_in(
    tmp_path: Path, home: Path
) -> None:
    slots = Slots(POOL, MachineSlots(2), tmp_path / "slots.json")
    slots.claim("run-b", "wf-b")
    slots.claim("run-a", "wf-a")
    (home / ".env").write_text("ANTHROPIC_API_KEY=sk-held\n", encoding="utf-8")
    async with httpx.AsyncClient() as http:
        advertiser = Advertiser(
            http, "http://api.test", "pc-1", {POOL: slots}, harnesses=lambda: ["claude-code", "codex"]
        )

        (pool,) = advertiser.heartbeat()["pools"]

    assert (pool["free"], pool["runs"], pool["version"]) == (0, ["run-a", "run-b"], VERSION)
    assert pool["harness_sign_ins"] == {"claude-code": "api key", "codex": "missing"}
    assert "sk-held" not in str(pool)


async def test_the_record_status_reads_names_the_secrets_the_loaded_scripts_lack(tmp_path: Path, home: Path) -> None:
    version = ProjectWorkflows("acme", "o/acme", "a" * 40, tmp_path, "v", (ReadsWithASecret,))
    workers = VersionWorkers(None, None, None, None, Machine("pc", {}), None)
    workers.on_pools["acme", "v"] = version, None
    record, slots = tmp_path / "beat.json", Slots(POOL, MachineSlots(1), tmp_path / "slots.json")
    transport = httpx.MockTransport(lambda _request: httpx.Response(200))
    async with httpx.AsyncClient(transport=transport) as http:
        advertiser = Advertiser(http, "http://api.test", "pc-1", {POOL: slots}, record=record)
        advertiser.scripts_missing = workers.scripts_missing

        await advertiser.beat()
        (lacking,) = json.loads(record.read_text(encoding="utf-8"))["pools"]
        (home / ".env").write_text(f"{SCRIPT_SECRET}=token\n", encoding="utf-8")
        await advertiser.beat()
        (supplied,) = json.loads(record.read_text(encoding="utf-8"))["pools"]

    assert lacking["script_secrets_missing"] == [SCRIPT_SECRET]
    assert "script_secrets_missing" not in supplied


@pytest.mark.parametrize(
    ("status", "refused"), [(403, "403, bound elsewhere"), (401, "401, bound elsewhere"), (503, None)]
)
async def test_the_record_status_reads_says_why_the_api_refused_the_heartbeat(
    tmp_path: Path, status: int, refused: str | None
) -> None:
    record, slots = tmp_path / "beat.json", Slots(POOL, MachineSlots(1), tmp_path / "slots.json")
    transport = httpx.MockTransport(lambda _request: httpx.Response(status, json={"detail": "bound elsewhere"}))
    async with httpx.AsyncClient(transport=transport) as http:
        await Advertiser(http, "http://api.test", "pc-1", {POOL: slots}, record=record).beat()

    written = json.loads(record.read_text(encoding="utf-8"))
    assert (written["ok"], written["refused"]) == (False, refused)


async def test_the_record_keeps_the_apis_last_answer_and_its_time_while_the_api_is_away(tmp_path: Path) -> None:
    record, slots = tmp_path / "beat.json", Slots(POOL, MachineSlots(1), tmp_path / "slots.json")
    pools = [{"pool": POOL, "pause": {"until": None}, "runs": []}]
    answers = iter([httpx.Response(200, json={"woke": [], "pools": pools}), httpx.Response(503), httpx.Response(503)])
    async with httpx.AsyncClient(transport=httpx.MockTransport(lambda _request: next(answers))) as http:
        await Advertiser(http, "http://api.test", "pc-1", {POOL: slots}, record=record).beat()
        answered = json.loads(record.read_text(encoding="utf-8"))
        for _ in range(2):  # each a runner started again: the answer is on disk
            await Advertiser(http, "http://api.test", "pc-1", {POOL: slots}, record=record).beat()

    kept = json.loads(record.read_text(encoding="utf-8"))
    assert answered["answer"] == {"at": answered["sent_at"], "pools": pools}
    assert (kept["ok"], kept["answer"]) == (False, answered["answer"])


def test_a_subscription_wins_over_an_api_key_unless_the_pools_own_file_empties_it(home: Path) -> None:
    (home / ".env").write_text("CLAUDE_CODE_OAUTH_TOKEN=token\nANTHROPIC_API_KEY=key\n", encoding="utf-8")
    (home / "codex").mkdir()
    (home / "codex" / "auth.json").write_text("{}", encoding="utf-8")
    ran = ["claude-code", "codex"]
    assert sign_ins_held(ran, POOL) == {"claude-code": "subscription", "codex": "subscription"}

    own = pool_env_file(home, POOL)
    own.parent.mkdir()
    own.write_text("CLAUDE_CODE_OAUTH_TOKEN=\n", encoding="utf-8")

    assert sign_ins_held(ran, POOL)["claude-code"] == "api key"


def test_a_machine_never_asked_which_harnesses_it_runs_says_those_it_can_sign_in(home: Path) -> None:
    (home / ".env").write_text("OPENROUTER_API_KEY=key\n", encoding="utf-8")
    assert sign_ins_held(None, POOL) == {"pi": "api key"}
