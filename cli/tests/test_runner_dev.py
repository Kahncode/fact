"""`fact runner join --dev` and `configure --dev` set up `fact dev`'s runner, in the checkout's own ignored files."""

# ruff: noqa: F811 - the tests take the fixtures imported from runner_home_fakes by name

from collections.abc import Iterator
from pathlib import Path

import pytest
import yaml
from dotenv import dotenv_values
from fact.cli.dev_lock import LOCK_NAME, DevLock
from fact.cli.harness_setup import CLAUDE
from fact.cli.runner_dev_home import with_section, with_value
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


@pytest.mark.usefixtures("running", "api", "machine")
def test_configure_dev_saves_the_reserves_beside_what_the_file_says_and_in_the_pins(
    checkout: Path, settings: Settings, person: Person
) -> None:
    with (checkout / "fact.yaml").open("a", encoding="utf-8") as committed:
        committed.write("claude:\n  reserve:\n    weekly: 0.2\n")
    local = checkout / "fact.local.yaml"
    account = "claude:\n  # my own account\n  usage_source: login # the same\n"
    local.write_text(LOCAL + account, encoding="utf-8")
    person.answers = {"Which harnesses": [[CLAUDE]], "CLAUDE_CODE_OAUTH_TOKEN": CLAUDE_TOKEN}
    _run(*JOIN)
    assert local.read_text(encoding="utf-8").endswith(account)  # `join` asks no reserve
    person.answers = {"five-hour": "30"}

    _run("runner", "configure", "--dev")

    written = local.read_text(encoding="utf-8")
    # the weekly one offered is the committed file's
    assert written.endswith(f"{account}  reserve: {{five_hour: 0.3, weekly: 0.2}}\n")
    assert "# the port\n" in written
    pin = settings.pinned_dir / "factory" / ("a" * 40)
    assert (pin / "fact.local.yaml").read_text(encoding="utf-8") == written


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


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("", "c:\n  r:\n    w: 0.2\n"),
        ("a: 1 # one\n", "a: 1 # one\nc:\n  r:\n    w: 0.2\n"),
        (
            "c:\n  r:\n    w: 0.1 # mine\n    # note\n    f: 1\nb: 2\n",
            "c:\n  r:\n    w: 0.2 # mine\n    # note\n    f: 1\nb: 2\n",
        ),
        (
            "c:\n    r:\n        f: 1 # one\n\n# b's\nb: 2",
            "c:\n    r:\n        f: 1 # one\n        w: 0.2\n\n# b's\nb: 2",
        ),
        ("c: {u: x, r: {f: 1}} # mine\nb: 2\n", "c: {u: x, r: {f: 1, w: 0.2}} # mine\nb: 2\n"),
        ("c: # mine\nb: 2\n", "c: {r: {w: 0.2}} # mine\nb: 2\n"),
        ("{b: 2}", "{b: 2, c: {r: {w: 0.2}}}"),
    ],
)
def test_one_value_is_set_and_the_rest_stays_as_written(text: str, expected: str) -> None:
    assert with_value(text, ("c", "r", "w"), 0.2) == expected
