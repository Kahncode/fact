"""
What `fact runner join` and `configure` ask a person, and what the answers change on the machine.

The person is `Person`, which answers by the question's words; the machine (Docker, its size, the harnesses) is a
stand-in, and nothing is installed or started.
"""

# ruff: noqa: F811 - the tests take the fixtures imported from runner_home_fakes by name

from pathlib import Path

import pytest
from fact.cli import harness_setup, machine_size
from fact.cli.harness_setup import CLAUDE, CODEX, PI, secret_problem
from fact.cli.runner_home import Home
from runner_home_fakes import (
    FakeService,
    StandInApi,
    _config,
    _join,
    api,  # noqa: F401 - fixture
    home,  # noqa: F401 - fixture
    service,  # noqa: F401 - fixture
)
from runner_join_fakes import CLAUDE_TOKEN, JOIN, Person, _run, machine, person, ran  # noqa: F401 - fixtures

WITH_A_KEY = {"How does Codex sign in?": "api key"}


@pytest.mark.usefixtures("api")
def test_join_asks_for_all_the_machine_needs_and_never_shows_a_secret(
    home: Path, person: Person, service: FakeService
) -> None:
    person.answers = {"harnesses": (CLAUDE,), "runs at once": 3, "CLAUDE_CODE_OAUTH_TOKEN (": CLAUDE_TOKEN}

    output = _run(*JOIN)

    assert person.offered["Which harnesses will it run?"] == []  # none ticked by default

    assert person.offered["How many runs at once on this machine?"] == 4  # 4 CPUs, 16 GB  # noqa: PLR2004
    runner = _config(home)["runner"]
    assert (runner["slots"], runner["harnesses"]) == (3, ["claude-code"])
    assert runner["pools"] == [{"pool": "acme/docker", "token_env": "FACT_POOL_TOKEN_1", "type": "docker"}]
    assert f"CLAUDE_CODE_OAUTH_TOKEN={CLAUDE_TOKEN}" in (home / ".env").read_text(encoding="utf-8")
    assert service.calls == ["install", "start"]
    assert CLAUDE_TOKEN not in output + "".join(person.told) + (home / "fact.yaml").read_text(encoding="utf-8")


@pytest.mark.usefixtures("api")
def test_a_second_project_is_asked_only_what_the_machine_does_not_have(home: Path, person: Person) -> None:
    person.answers = {"harnesses": (CLAUDE,), "CLAUDE_CODE_OAUTH_TOKEN (": CLAUDE_TOKEN}
    _run(*JOIN)
    person.asked.clear()
    del person.answers["harnesses"]  # takes those ticked: the machine's

    _join("--pool", "beta/box", "--token", "tok-beta")

    assert not any("at once" in q or "hidden" in q for q in person.asked)  # its slots and its token are the machine's
    assert (
        f"Claude Code signs in with a subscription, CLAUDE_CODE_OAUTH_TOKEN in {home / '.env'}. Keep it?"
        in person.asked
    )
    assert _config(home)["runner"]["harnesses"] == ["claude-code"]
    assert [p["pool"] for p in _config(home)["runner"]["pools"]] == ["acme/docker", "beta/box"]


@pytest.mark.usefixtures("api")
def test_a_secret_for_one_project_goes_in_its_own_file(home: Path, person: Person) -> None:
    person.answers = {
        **WITH_A_KEY,
        "harnesses": (CODEX,),
        "CODEX_API_KEY (": "sk-acme",
        "Use this CODEX_API_KEY": False,
    }
    _run(*JOIN)
    assert "CODEX_API_KEY=sk-acme" in (home / "pools" / "acme.docker.env").read_text(encoding="utf-8")
    assert "CODEX_API_KEY" not in (home / ".env").read_text(encoding="utf-8")


@pytest.mark.usefixtures("api")
def test_quitting_keeps_the_secrets_given_and_joins_nothing(home: Path, person: Person, service: FakeService) -> None:
    person.answers = {
        "harnesses": (CLAUDE, CODEX),
        "CLAUDE_CODE_OAUTH_TOKEN (": CLAUDE_TOKEN,
        "How does Codex": KeyboardInterrupt(),
    }

    output = _run(*JOIN, code=1)

    assert "acme/docker is not joined" in output
    assert CLAUDE_TOKEN in (home / ".env").read_text(encoding="utf-8")
    assert not (home / "fact.yaml").exists()
    assert service.calls == []


@pytest.mark.usefixtures("api")
def test_a_factory_pool_is_never_offered_to_run_without_a_sandbox(home: Path, person: Person) -> None:
    _join("--pool", "_factory/docker", "--token", "tok-factory")
    assert not any("How should this machine run" in q for q in person.asked)
    assert _config(home)["runner"]["pools"][0]["type"] == "docker"


@pytest.mark.parametrize(
    ("run_type", "offered"),
    [("local", ["Claude Code", "Codex"]), ("docker", ["Claude Code"])],
)
@pytest.mark.usefixtures("api", "home")
def test_a_missing_harness_is_installed_only_where_it_runs_and_once_agreed(
    person: Person,
    machine: dict[str, str | None],
    monkeypatch: pytest.MonkeyPatch,
    run_type: str,
    offered: list[str],
) -> None:
    machine["claude"] = None
    installed: list[str] = []
    monkeypatch.setattr(harness_setup, "install", lambda h: installed.append(h.name) or True)
    person.answers = {**WITH_A_KEY, "Which harnesses": [[CLAUDE, CODEX]], "Install Codex": False}

    _run(*JOIN, "--type", run_type, "--slots", "1")

    assert [q.removeprefix("Install ").removesuffix(" now?") for q in person.asked if "Install" in q] == offered
    assert installed == ["Claude Code"]  # Codex was refused


@pytest.mark.usefixtures("api")
def test_yes_asks_nothing(home: Path, person: Person) -> None:
    _run(*JOIN, "--yes")
    assert person.asked == []
    assert _config(home)["runner"]["pools"] == [{"pool": "acme/docker", "token_env": "FACT_POOL_TOKEN_1"}]


@pytest.mark.usefixtures("api")
def test_configure_with_an_option_changes_that_alone_and_asks_nothing(home: Path, person: Person) -> None:
    _run(*JOIN, "--yes")
    config = home / "fact.yaml"
    config.write_text(config.read_text(encoding="utf-8").replace("acme/docker\n", "acme/docker\n    memory: 4g\n"))

    _run("runner", "configure", "--slots", "6")
    runner = _config(home)["runner"]
    assert (runner["slots"], runner["pools"][0]["memory"]) == (6, "4g")

    _run("runner", "configure", "--type", "local")
    runner = _config(home)["runner"]
    assert runner["slots"] == 6  # noqa: PLR2004
    assert runner["pools"] == [{"pool": "acme/docker", "token_env": "FACT_POOL_TOKEN_1", "type": "local"}]
    assert person.asked == []


@pytest.mark.usefixtures("api")
def test_configure_asks_again_with_what_is_set_as_the_defaults(home: Path, person: Person) -> None:
    _run(*JOIN, "--yes", "--slots", "5", "--type", "local")
    with (home / ".env").open("a", encoding="utf-8") as env:
        env.write("CODEX_API_KEY=sk-old\n")
    person.answers = {"Codex signs in": False, "CODEX_API_KEY (": "sk-added"}

    _run("runner", "configure")

    assert person.offered["Which harnesses will it run?"] == [CODEX]  # never asked: what it signs in with
    assert person.offered["How does Codex sign in?"] == "api key"

    assert person.offered["How should this machine run tasks?"] == "local"
    assert person.offered["How many runs at once on this machine?"] == 5  # noqa: PLR2004
    assert "CODEX_API_KEY=sk-added" in (home / ".env").read_text(encoding="utf-8")


@pytest.mark.usefixtures("home", "api")
def test_configure_without_a_terminal_names_what_it_needs() -> None:
    _run(*JOIN)
    assert "--slots" in _run("runner", "configure", code=1)


@pytest.mark.usefixtures("home", "api")
def test_each_harness_ticked_is_asked_a_subscription_or_an_api_key_with_what_each_is_best_for(
    person: Person, machine: dict[str, str | None]
) -> None:
    machine["codex"] = "/bin/codex"
    person.answers = {"harnesses": (CLAUDE, CODEX, PI)}

    _run(*JOIN)

    ways = [q for q in person.asked if "sign in?" in q]
    assert ways == ["How does Claude Code sign in?", "How does Codex sign in?"]  # Pi takes a provider's key alone
    for question in ways:
        subscription, api_key = person.hints[question]
        assert "your own machine" in subscription
        assert "server" in api_key
    assert "Pi's model provider?" in person.asked


@pytest.mark.usefixtures("api")
def test_a_claude_subscription_runs_setup_token_and_an_api_key_takes_its_place(
    home: Path, person: Person, ran: list[list[str]]
) -> None:
    person.answers = {"harnesses": (CLAUDE,), "CLAUDE_CODE_OAUTH_TOKEN (": CLAUDE_TOKEN}
    _run(*JOIN)
    assert ran == [["/bin/claude", "setup-token"]]

    person.answers |= {"Keep it?": False, "How does Claude": "api key", "ANTHROPIC_API_KEY (": "sk-ant-api"}
    _run("runner", "configure")

    env = Home(home).env()
    assert env["ANTHROPIC_API_KEY"] == "sk-ant-api"
    assert "CLAUDE_CODE_OAUTH_TOKEN" not in env  # the runner would sign in with it, not with the key
    assert len(ran) == 1


@pytest.mark.usefixtures("api")
def test_an_api_key_for_one_project_leaves_the_others_their_subscription(home: Path, person: Person) -> None:
    person.answers = {"harnesses": (CLAUDE,), "CLAUDE_CODE_OAUTH_TOKEN (": CLAUDE_TOKEN}
    _run(*JOIN)
    person.answers |= {
        "Keep it?": False,
        "How does Claude": "api key",
        "ANTHROPIC_API_KEY (": "sk-ant-api",
        "Use this ANTHROPIC_API_KEY": False,
    }

    _run("runner", "configure")

    assert Home(home).env()["CLAUDE_CODE_OAUTH_TOKEN"] == CLAUDE_TOKEN
    own = Home(home).env(home / "pools" / "acme.docker.env")
    assert own == {"ANTHROPIC_API_KEY": "sk-ant-api", "CLAUDE_CODE_OAUTH_TOKEN": ""}


def test_stop_tells_the_factory_for_every_pool(home: Path, api: StandInApi, service: FakeService) -> None:  # noqa: ARG001
    _run(*JOIN)
    _join("--pool", "beta/box", "--token", "tok-beta")
    service.is_running = True
    assert "shows it disconnected" in _run("runner", "stop")
    assert service.calls[-1] == "stop"
    assert api.stopped == ["tok-acme", "tok-beta"]


@pytest.mark.parametrize(
    ("name", "value", "fine"),
    [
        ("CLAUDE_CODE_OAUTH_TOKEN", CLAUDE_TOKEN, True),
        ("CLAUDE_CODE_OAUTH_TOKEN", "sk-other", False),
        ("CODEX_API_KEY", "two words", False),
        ("CODEX_API_KEY", "", True),  # to add later
    ],
)
def test_a_secrets_form_is_checked(name: str, value: str, *, fine: bool) -> None:
    assert (secret_problem(name)(value) == "") is fine


@pytest.mark.parametrize(("cpus", "memory", "slots"), [(32, 62, 31), (4, 16, 4), (8, 4, 2), (1, 1, 1)])
def test_slots_are_one_per_cpu_or_per_two_gigabytes_whichever_is_fewer(cpus: int, memory: int, slots: int) -> None:
    assert machine_size.MachineSize(cpus, memory).suggested_slots == slots
