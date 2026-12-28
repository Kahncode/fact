"""
A runner drops a pool once the API says its token is revoked (`revoked_pools`), and nothing else makes it drop one.

The home is a real `fact.yaml` and `.env` read through `Settings`; the API is a stand-in answering as the real one does
(`api/tests/test_revoked_pool_tokens.py`).
"""

from collections.abc import Callable
from http import HTTPStatus
from pathlib import Path

import httpx
import pytest
import yaml
from dotenv import dotenv_values
from fact.core import generations
from fact.core.dev_home_files import DEV_CHECKOUT_VAR, home_of
from fact.core.runner_auth import REVOKED_POOLS_HEADER
from fact.core.runner_home import DATA_DIR_VAR, pool_env_file
from fact.core.runner_home_files import Home
from fact.core.settings import CONFIG_VAR, Settings, pool_token, reset_settings
from fact.worker import runner_role
from fact.worker.capacity import Advertiser
from fact.worker.registry import ApiRegistry
from fact.worker.revoked_pools import RevokedPools
from fact.worker.runner_config import HomeWatch, pools_to_serve, read_again, set_credential
from fact.worker.runner_pools import RunnerPools, pools_problem
from structlog.testing import capture_logs

API = "http://api.test"
ACME, BETA = "acme/docker", "beta/box"


def _write_home(folder: Path, pools: dict[str, str], config: str = "fact.yaml") -> None:
    """Write the home as `join` leaves it: each pool's entry, its token in `.env` beside a secret of the machine's."""
    variables = {pool: f"FACT_POOL_TOKEN_{n}" for n, pool in enumerate(pools, start=1)}
    entries = [{"pool": pool, "token_env": name} for pool, name in variables.items()]
    data = {"api": {"url": API}, "runner": {"slots": 2, "pools": entries}}
    (folder / config).write_text(yaml.safe_dump(data), encoding="utf-8")
    env = "".join(f"{name}={pools[pool]}\n" for pool, name in variables.items())
    (folder / ".env").write_text(f"SHARED=1\n{env}", encoding="utf-8")


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    folder = tmp_path / "runner hömé"
    folder.mkdir()
    monkeypatch.setenv(CONFIG_VAR, str(folder / "fact.yaml"))
    monkeypatch.setenv(DATA_DIR_VAR, str(folder))
    reset_settings()
    return folder


def _held() -> dict[str, str]:
    """Return the pools the home names now, each with its token."""
    return {e.pool: t.get_secret_value() for e in Settings().runner.pools if (t := pool_token(e)) is not None}


def _files(folder: Path) -> list[bytes]:
    return [(folder / name).read_bytes() for name in ("fact.yaml", ".env")]


class Runner:
    """The parts of a runner that hear the API and serve its home's pools, calling `answer`."""

    def __init__(self, answer: Callable[[httpx.Request], httpx.Response]) -> None:
        self.calls: list[str] = []
        self.revoked = RevokedPools(lambda: home_of(Settings()))

        def called(request: httpx.Request) -> httpx.Response:
            self.calls.append(request.url.path)
            return answer(request)

        transport = httpx.MockTransport(called)
        self.http = httpx.AsyncClient(transport=transport, event_hooks={"response": [self.revoked.heard]})
        set_credential(self.http, Settings(), "pc")
        self.pools = RunnerPools(Settings(), None)
        self.pools.start()
        self.advertiser = Advertiser(self.http, API, "pc", self.pools.slots)

    async def read_again(self) -> None:
        await read_again(self.pools, self.http, "pc", lambda: self.revoked.unrevoked(Settings()))


def _naming(status: int, *pools: str) -> httpx.Response:
    return httpx.Response(status, json={"detail": "no"}, headers={REVOKED_POOLS_HEADER: ",".join(pools)})


async def test_a_revoked_pool_leaves_the_home_and_the_others_go_on(home: Path) -> None:
    _write_home(home, {ACME: "tok-acme", BETA: "tok-beta"})
    own = pool_env_file(home, ACME)
    own.parent.mkdir()
    own.write_text("ANTHROPIC_API_KEY=sk\n", encoding="utf-8")
    runner = Runner(lambda _request: _naming(200, ACME))

    with capture_logs() as logs:
        await runner.advertiser.beat()
    await runner.read_again()

    assert _held() == {BETA: "tok-beta"}
    assert dotenv_values(home / ".env") == {"SHARED": "1", "FACT_POOL_TOKEN_2": "tok-beta"}
    assert own.is_file()  # the person's own secrets
    assert (runner.pools.served, runner.http.headers["Authorization"]) == ([BETA], "Bearer tok-beta")
    (said,) = [entry for entry in logs if entry["event"] == "runner_pool_revoked"]
    assert said["pool"] == ACME
    assert "tok-acme" not in str(logs)


async def test_a_pool_joined_again_with_a_new_token_stays(home: Path) -> None:
    _write_home(home, {ACME: "tok-old"})

    def rejoined_meanwhile(_request: httpx.Request) -> httpx.Response:
        _write_home(home, {ACME: "tok-new"})
        return _naming(401, ACME)

    runner = Runner(rejoined_meanwhile)
    await runner.advertiser.beat()
    await runner.read_again()

    assert _held() == {ACME: "tok-new"}
    assert (runner.pools.served, runner.http.headers["Authorization"]) == ([ACME], "Bearer tok-new")


def _unreachable(request: httpx.Request) -> httpx.Response:
    msg = "no route"
    raise httpx.ConnectError(msg, request=request)


@pytest.mark.parametrize(
    "answer",
    [
        _unreachable,
        lambda _request: _naming(503, ACME),
        lambda _request: _naming(403, ACME),
        lambda _request: httpx.Response(401, json={"detail": "invalid credentials"}),
    ],
    ids=["unreachable", "5xx", "403", "401 naming none"],
)
async def test_nothing_else_changes_the_home(home: Path, answer: Callable[[httpx.Request], httpx.Response]) -> None:
    _write_home(home, {ACME: "tok-acme"})
    before = _files(home)
    runner = Runner(answer)

    await runner.advertiser.beat()
    await runner.read_again()

    assert _files(home) == before
    assert runner.pools.served == [ACME]


async def test_a_runner_whose_last_pool_is_revoked_calls_nothing_until_another_is_joined(home: Path) -> None:
    _write_home(home, {ACME: "tok-acme"})
    answers = iter([_naming(401, ACME)])
    runner = Runner(lambda _request: next(answers, httpx.Response(200)))
    registry = ApiRegistry(runner.http, API, lambda: "Authorization" in runner.http.headers)

    await runner.advertiser.beat()
    await runner.read_again()
    await runner.advertiser.beat()

    assert runner.pools.served == []
    assert await registry.projects() == []  # its projects are dropped as any it serves no more
    assert len(runner.calls) == 1

    _write_home(home, {BETA: "tok-beta"})  # `fact runner join`
    await runner.read_again()
    await runner.advertiser.beat()

    assert (runner.pools.served, runner.http.headers["Authorization"]) == ([BETA], "Bearer tok-beta")
    assert len(runner.calls) == 2  # noqa: PLR2004


async def test_a_pool_in_no_file_is_served_no_more(home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """`fact runner --pool --token` gives its pools in the environment, which no change to the home takes back."""
    _write_home(home, {})
    given = '[{"pool": "acme/docker", "token": "tok-acme"}, {"pool": "beta/box", "token": "tok-beta"}]'
    monkeypatch.setenv("FACT_RUNNER__POOLS", given)
    runner = Runner(lambda _request: _naming(200, ACME))

    await runner.advertiser.beat()
    await runner.read_again()

    assert runner.pools.served == [BETA]


async def test_fact_devs_runner_removes_the_pool_from_its_checkout_and_every_pin(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    checkout, data = tmp_path / "checkout", tmp_path / "data"
    pin = data / "pinned" / "factory" / ("a" * 40)
    for folder in (checkout, pin):
        folder.mkdir(parents=True)
        (folder / "fact.yaml").write_text(yaml.safe_dump({"data_dir": str(data)}), encoding="utf-8")
        _write_home(folder, {ACME: "tok-acme", BETA: "tok-beta"}, "fact.local.yaml")
    (pin / "pyproject.toml").touch()
    committed = (checkout / "fact.yaml").read_bytes()
    monkeypatch.setenv(CONFIG_VAR, str(pin / "fact.yaml"))  # its runner runs from the pin
    monkeypatch.setenv("FACT_ENV", "local")
    monkeypatch.setenv(DEV_CHECKOUT_VAR, str(checkout))
    reset_settings()

    await Runner(lambda _request: _naming(200, ACME)).advertiser.beat()

    assert _held() == {BETA: "tok-beta"}  # the pin's copy, which the runner reads again
    for folder in (checkout, pin):
        local = yaml.safe_load((folder / "fact.local.yaml").read_text(encoding="utf-8"))
        assert [entry["pool"] for entry in local["runner"]["pools"]] == [BETA]
        assert "tok-acme" not in (folder / ".env").read_text(encoding="utf-8")
    assert (checkout / "fact.yaml").read_bytes() == committed


async def test_a_runner_started_with_no_pool_waits_for_one_to_be_joined(home: Path) -> None:
    _write_home(home, {})
    idled, looks = list[str](), 0

    async def sleep(_seconds: float) -> None:
        nonlocal looks
        looks += 1
        if looks == 3:  # noqa: PLR2004
            _write_home(home, {BETA: "tok-beta"})

    settings = await pools_to_serve(
        Settings,
        lambda read: pools_problem(read, ()),
        HomeWatch(home, 0.0),
        idle=lambda: idled.append("idle"),
        sleep=sleep,
        clock=lambda: 0.0,
    )

    assert [entry.pool for entry in settings.runner.pools] == [BETA]
    assert (idled, looks) == (["idle"], 3)


async def test_a_runner_whose_pools_are_all_revoked_at_its_start_drops_them_and_starts_again(
    home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _write_home(home, {ACME: "tok-acme"})
    directory = generations.generations_dir(home)
    generation = generations.create(directory, "a" * 40)
    served: list[list[str]] = []

    async def serve_pools(settings: Settings, _generation: str, _options: object, **parts: object) -> None:
        served.append([entry.pool for entry in settings.runner.pools])
        if len(served) > 1:
            return  # it serves
        revoked = parts["revoked"]
        assert isinstance(revoked, RevokedPools)
        request = httpx.Request("POST", API, headers={"Authorization": "Bearer tok-acme"})
        refused = _naming(HTTPStatus.UNAUTHORIZED, ACME)
        refused.request = request
        await revoked.heard(refused)  # its first call: a Temporal JWT
        assert _held() == {}
        Home(home).set_env("FACT_POOL_TOKEN_1", "tok-beta")
        Home(home).write({"api": {"url": API}, "runner": {"pools": [{"pool": BETA, "token_env": "FACT_POOL_TOKEN_1"}]}})
        refused.raise_for_status()

    monkeypatch.setattr(runner_role, "_serve_pools", serve_pools)

    await runner_role.run_runner(generation.id)

    assert served == [[ACME], [BETA]]
