"""`fact runner join --dev` and `configure --dev` set up `fact dev`'s runner, in the checkout's own ignored files."""

# ruff: noqa: F811 - the tests take the fixtures imported from runner_home_fakes by name

from collections.abc import Iterator
from pathlib import Path

import pytest
import yaml
from dotenv import dotenv_values
from fact.cli.dev_lock import LOCK_NAME, DevLock
from fact.cli.harness_setup import CLAUDE
from fact.core.dev_home_files import with_section
from fact.core.settings import REPO_ROOT, Settings
from runner_home_fakes import FakeService, api, docker_info, home, service  # noqa: F401 - fixtures
from runner_join_fakes import CLAUDE_TOKEN, Person, _run, machine, person  # noqa: F401 - fixtures

JOIN = ["runner", "join", "--dev", "--pool", "acme/docker", "--token", "tok-acme"]
LOCAL = "# my own\nlog_level: DEBUG\nrunner:\n  slots: 2\n\n# the port\napi:\n  port: 8100\n"


@pytest.fixture
def checkout(home: Path, settings: Settings) -> Path:  # noqa: ARG001 - `home` first: it unsets the settings' file
    """Give a checkout with its own settings, and a pin of it."""
    folder = settings.data_dir.parent
    (folder / "fact.local.yaml").write_text(LOCAL, encoding="utf-8")
    (folder / ".env").write_text("# mine\nOTHER=1\n", encoding="utf-8")
    pin = settings.pinned_dir / "factory" / ("a" * 40)
    pin.mkdir(parents=True)
    (pin / "pyproject.toml").touch()
    return folder


@pytest.fixture
def running(settings: Settings) -> Iterator[None]:
    """Hold the lock as the `fact dev` of the checkout does."""
    lock = DevLock(settings.data_dir / LOCK_NAME, source=REPO_ROOT)
    lock.acquire()
    yield
    lock.release()


@pytest.mark.usefixtures("running", "api")
def test_join_dev_asks_and_saves_to_the_checkouts_own_files_and_its_pins(
    checkout: Path,
    settings: Settings,
    person: Person,
    machine: dict[str, str | None],
    service: FakeService,
) -> None:
    committed = (checkout / "fact.yaml").read_bytes()
    machine["docker"] = docker_info()  # a system daemon, which an installed runner refuses
    person.answers = {"Which harnesses": [[CLAUDE]], "CLAUDE_CODE_OAUTH_TOKEN": CLAUDE_TOKEN}

    said = _run(*JOIN)

    assert "acme/docker is connected" in said
    written = (checkout / "fact.local.yaml").read_text(encoding="utf-8")
    assert yaml.safe_load(written) == {
        "log_level": "DEBUG",
        "runner": {
            "slots": 2,
            "harnesses": ["claude-code"],
            "pools": [{"pool": "acme/docker", "token_env": "FACT_POOL_TOKEN_1", "type": "docker"}],
        },
        "api": {"port": 8100},
    }
    assert "# my own\n" in written
    assert "# the port\n" in written
    secrets = {"OTHER": "1", "CLAUDE_CODE_OAUTH_TOKEN": CLAUDE_TOKEN, "FACT_POOL_TOKEN_1": "tok-acme"}
    assert dotenv_values(checkout / ".env") == secrets
    assert not any("Use this" in question for question in person.asked)  # a sign-in is every local project's
    assert (checkout / "fact.yaml").read_bytes() == committed
    assert service.calls == []
    pin = settings.pinned_dir / "factory" / ("a" * 40)  # the runner of a version running from it reads these
    assert (pin / "fact.local.yaml").read_text(encoding="utf-8") == written
    assert dotenv_values(pin / ".env") == secrets

    _run("runner", "join", "--dev", "--yes", "--pool", "beta/box", "--token", "tok-beta", "--type", "local")
    pools = yaml.safe_load((checkout / "fact.local.yaml").read_text(encoding="utf-8"))["runner"]["pools"]
    assert [p["pool"] for p in pools] == ["acme/docker", "beta/box"]

    person.asked.clear()
    person.answers = {"What to configure": "beta/box", "How should this machine": "docker"}
    _run("runner", "configure", "--dev")
    assert len(person.asked) == 2  # noqa: PLR2004 - which pool, and how it runs: no sign-in of its own

    person.answers = {}  # All pools
    _run("runner", "configure", "--dev")
    assert any("How many runs" in question for question in person.asked)
    assert not any("How much" in question for question in person.asked)  # the settings files hold the usage reserves


@pytest.mark.usefixtures("api", "machine")
@pytest.mark.parametrize("source", [None, "elsewhere"])
def test_dev_changes_nothing_without_the_fact_dev_of_this_checkout(
    checkout: Path, settings: Settings, source: str | None
) -> None:
    lock = DevLock(settings.data_dir / LOCK_NAME, source=checkout / "elsewhere")
    if source:
        lock.acquire()
    try:
        said = _run(*JOIN, "--yes", code=1)
    finally:
        lock.release()

    assert (str(checkout / "elsewhere") if source else "`fact dev` is not running") in said
    assert (checkout / "fact.local.yaml").read_text(encoding="utf-8") == LOCAL
    assert dotenv_values(checkout / ".env") == {"OTHER": "1"}


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("", "runner:\n  slots: 1\n"),
        ("# note\n", "# note\nrunner:\n  slots: 1\n"),
        ("a: 1", "a: 1\nrunner:\n  slots: 1\n"),
        ("runner: {slots: 3}\n# b's\nb: 2\n", "runner:\n  slots: 1\n# b's\nb: 2\n"),
        ("{a: 1}", "a: 1\nrunner:\n  slots: 1\n"),
    ],
)
def test_a_section_is_replaced_and_the_rest_stays_as_written(text: str, expected: str) -> None:
    assert with_section(text, "runner", {"slots": 1}) == expected
