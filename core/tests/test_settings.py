# ruff: noqa: PLR2004
from collections.abc import Iterator
from pathlib import Path

import pytest
from fact.core.settings import REPO_ROOT, AppEnv, Settings, get_settings, override_settings_class, reset_settings
from fact.core.settings_sections import ProjectRef


@pytest.fixture(autouse=True)
def _isolated(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    for var in ("FACT_ENV", "FACT_TEMPORAL__ADDRESS", "FACT_DATA_DIR"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("FACT_CONFIG", str(tmp_path / "fact.yaml"))
    reset_settings()
    yield
    reset_settings()


@pytest.mark.parametrize(
    ("host", "url"),
    [
        ("127.0.0.1", "http://127.0.0.1:9000"),
        ("0.0.0.0", "http://127.0.0.1:9000"),  # noqa: S104
        ("::", "http://[::1]:9000"),
        ("::1", "http://[::1]:9000"),
        ("[::1]", "http://[::1]:9000"),
    ],
)
def test_api_url_maps_wildcard_hosts_to_loopback(host: str, url: str) -> None:
    assert Settings(api={"host": host, "port": 9000}).api_url == url


def test_api_url_is_the_configured_url_when_set() -> None:
    assert Settings(api={"host": "::", "url": "https://app.example/"}).api_url == "https://app.example"


def test_the_production_overlay_loads(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FACT_CONFIG", str(REPO_ROOT / "fact.yaml"))
    monkeypatch.setenv("FACT_ENV", "production")
    s = Settings()
    assert s.env is AppEnv.PRODUCTION
    assert not s.is_dev_environment()
    assert s.data_dir == Path("/data")
    assert s.api_url == "http://api.railway.internal:8000"
    assert s.temporal.address == "temporal.railway.internal:7236"
    assert s.github_webhooks
    assert {p.name: p.type for p in s.pools} == {"docker": None}  # the factory's own pool alone, run by its runners
    assert s.factory.runner_pool == "docker"
    assert s.projects == []  # fact.yaml's deprecated list is not imported hosted


def test_fact_yaml_holds_only_the_factorys_own_pool(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FACT_CONFIG", str(REPO_ROOT / "fact.yaml"))
    s = Settings()
    assert [(p.name, p.type) for p in s.pools] == [("docker", None)]  # every other pool is its project's
    assert s.factory.runner_pool == "docker"
    # the entry the runner `fact dev` starts serves it with: how it runs it is the runner's
    assert [(e.pool, e.type, e.token) for e in s.runner.pools] == [("_factory/docker", "docker", None)]


def test_yaml_loading(tmp_path: Path) -> None:
    (tmp_path / "fact.yaml").write_text(
        "data_dir: ~/other\n"
        "temporal:\n  namespace: ns\n"
        "projects:\n  - name: fact\n    home: Kahncode/fact\n    path: .\n",
        encoding="utf-8",
    )
    s = Settings()
    assert s.data_dir == Path.home() / "other"
    assert s.temporal.namespace == "ns"
    assert s.temporal.address == "localhost:7233"  # untouched sibling keeps its default
    assert s.projects == [ProjectRef(name="fact", home="Kahncode/fact", path=Path())]


def test_env_overlay(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "fact.yaml").write_text("api:\n  port: 1111\nconcurrency:\n  max_failed_runs: 5\n", encoding="utf-8")
    (tmp_path / "fact.dev.yaml").write_text("api:\n  port: 2222\n", encoding="utf-8")
    assert Settings().api.port == 1111  # no overlay for env local
    monkeypatch.setenv("FACT_ENV", "dev")
    s = Settings()
    assert s.env is AppEnv.DEV
    assert s.api.port == 2222
    assert s.concurrency.max_failed_runs == 5


def test_env_var_overrides_yaml(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "fact.yaml").write_text("temporal:\n  address: yaml:1\n", encoding="utf-8")
    monkeypatch.setenv("FACT_TEMPORAL__ADDRESS", "x:1")
    assert get_settings().temporal.address == "x:1"


def test_dotenv_next_to_config(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "fact.yaml").write_text("temporal:\n  address: yaml:1\n", encoding="utf-8")
    (tmp_path / ".env").write_text("FACT_TEMPORAL__ADDRESS=dotenv:2\nFACT_GITHUB_APP_ID=42\n", encoding="utf-8")
    assert Settings().temporal.address == "dotenv:2"
    monkeypatch.setenv("FACT_TEMPORAL__ADDRESS", "env:3")
    assert Settings().temporal.address == "env:3"


def test_dotenv_selects_overlay(tmp_path: Path) -> None:
    (tmp_path / ".env").write_text("FACT_ENV=test\n", encoding="utf-8")
    (tmp_path / "fact.test.yaml").write_text("api:\n  port: 3333\n", encoding="utf-8")
    assert Settings().api.port == 3333


def test_get_settings_is_cached_and_resettable(monkeypatch: pytest.MonkeyPatch) -> None:
    first = get_settings()
    assert get_settings() is first
    monkeypatch.setenv("FACT_TEMPORAL__ADDRESS", "y:2")
    assert get_settings().temporal.address == "localhost:7233"
    reset_settings()
    assert get_settings().temporal.address == "y:2"


def test_yaml_env_var_expansion(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    secret = tmp_path / "secret.txt"
    secret.write_text("from-file\n", encoding="utf-8")
    monkeypatch.setenv("TEMPORAL_HOST", "t.example")
    (tmp_path / "fact.yaml").write_text(
        f"temporal:\n  address: ${{TEMPORAL_HOST}}:7233\n  namespace: ${{{secret.as_posix()}}}\n"
        "api:\n  host: ${UNSET_VAR_FOR_TEST}\n",
        encoding="utf-8",
    )
    s = Settings()
    assert s.temporal.address == "t.example:7233"
    assert s.temporal.namespace == "from-file"
    assert s.api.host == "${UNSET_VAR_FOR_TEST}"  # unresolved references stay as written


def test_override_settings_class_only_before_first_load() -> None:
    class AppSettings(Settings):
        extra_flag: bool = True

    override_settings_class(AppSettings)
    assert isinstance(get_settings(), AppSettings)
    with pytest.raises(RuntimeError):
        override_settings_class(AppSettings)


def test_override_after_load_fails() -> None:
    get_settings()
    with pytest.raises(RuntimeError):
        override_settings_class(Settings)


def test_the_factory_runs_on_one_of_its_own_pools() -> None:
    with pytest.raises(ValueError, match=r"factory\.runner_pool 'docker' is not one of the factory's pools"):
        Settings(factory={"runner_pool": "docker"})  # the default pools: `local` alone


def test_a_runner_pool_is_named_with_its_project_and_its_token_comes_from_its_variable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "fact.yaml").write_text(
        "runner:\n  pools:\n    - {pool: fact/docker, slots: 2, token_env: FACT_POOL_TOKEN_1}\n"
        "    - {pool: _factory/docker}\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("FACT_POOL_TOKEN_1", "fact_pool_one")
    first, second = Settings().runner.pools

    assert (first.pool, first.slots, first.pool_token().get_secret_value()) == ("fact/docker", 2, "fact_pool_one")
    assert second.pool_token() is None  # the factory's own credential
    with pytest.raises(ValueError, match="pool"):
        Settings(runner={"pools": [{"pool": "docker"}]})  # no project


def test_a_runner_pool_says_how_the_runner_runs_it_and_a_local_one_takes_no_sandbox_limit(tmp_path: Path) -> None:
    (tmp_path / "fact.yaml").write_text(
        "runner:\n  pools:\n    - {pool: fact/docker, memory: 2g, run_args: [--network=none]}\n"
        "    - {pool: acme/local, type: local}\n",
        encoding="utf-8",
    )
    docker, local = Settings().runner.pools

    assert (docker.type, docker.memory, docker.cpus, docker.pids, docker.run_args) == (
        "docker",  # the default
        "2g",
        4,
        4096,
        ["--network=none"],
    )
    assert local.type == "local"
    for limit in ({"memory": "8g"}, {"cpus": 2}, {"pids": 10}, {"run_args": []}):
        with pytest.raises(ValueError, match=f"{next(iter(limit))} only for type docker, not local"):
            Settings(runner={"pools": [{"pool": "acme/local", "type": "local", **limit}]})
