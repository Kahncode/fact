"""
What `fact runner configure` asks: all pools (the machine's settings), or one pool (how it runs, its own sign-ins).

The person and the machine are the stand-ins of `runner_join_fakes`; the runner home's files are real.
"""

# ruff: noqa: F811 - the tests take the fixtures imported from the fakes by name

from pathlib import Path

import pytest
from fact.cli import harness_setup
from fact.cli.harness_setup import CLAUDE, CODEX, PI
from fact.cli.runner_sign_in import GIVE, REMOVE
from fact.core.runner_home import held_login
from fact.core.runner_home_files import Home
from runner_home_fakes import (
    _config,
    _join,
    api,  # noqa: F401 - fixture
    home,  # noqa: F401 - fixture
    service,  # noqa: F401 - fixture
)
from runner_join_fakes import CLAUDE_TOKEN, JOIN, Person, _run, machine, person  # noqa: F401 - fixtures

MENU = "What to configure?"
BETA = ["--pool", "beta/box", "--token", "tok-beta", "--yes"]


@pytest.fixture
def joined(home: Path, api: object) -> Home:  # noqa: ARG001 - the API takes the tokens
    """Two pools joined, on a machine that runs Claude Code with a shared token."""
    _run(*JOIN, "--yes", "--slots", "5")
    _join(*BETA)
    found = Home(home)
    _runs_harnesses(found, "claude-code")
    found.set_env("CLAUDE_CODE_OAUTH_TOKEN", CLAUDE_TOKEN)
    return found


def _runs_harnesses(home: Home, *names: str) -> None:
    data = home.read()
    data["runner"]["harnesses"] = list(names)
    home.write(data)


def _own(home: Home) -> dict[str, str]:
    return home.env(home.folder / "pools" / "acme.docker.env")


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


@pytest.mark.usefixtures("home", "api")
def test_configure_without_a_terminal_names_what_it_needs() -> None:
    _run(*JOIN)
    assert "--slots" in _run("runner", "configure", code=1)


@pytest.mark.usefixtures("api", "home")
def test_the_menu_offers_all_pools_first_and_by_default_even_with_one_pool(person: Person) -> None:
    _run(*JOIN, "--yes")
    _run("runner", "configure")
    assert (person.choices[MENU], person.offered[MENU]) == ([None, "acme/docker"], None)

    _join(*BETA)
    _run("runner", "configure")
    assert person.choices[MENU] == [None, "acme/docker", "beta/box"]


def test_all_pools_asks_the_machines_settings_and_shares_what_is_given(joined: Home, person: Person) -> None:
    person.answers = {
        "runs at once": 3,
        "Which harnesses": (CODEX,),
        "How does Codex": "api key",
        "CODEX_API_KEY (": "sk-new",
    }

    _run("runner", "configure")

    assert person.offered["How many runs at once on this machine?"] == 5  # noqa: PLR2004
    assert person.offered["Which harnesses will it run?"] == [CLAUDE]
    assert not any(q.startswith("Use this") or "run tasks" in q for q in person.asked)
    runner = joined.read()["runner"]
    assert (runner["slots"], runner["harnesses"]) == (3, ["codex"])
    assert joined.env()["CODEX_API_KEY"] == "sk-new"
    assert joined.env()["CLAUDE_CODE_OAUTH_TOKEN"] == CLAUDE_TOKEN  # unticked, its secret stays
    assert not (joined.folder / "pools").exists()


def test_all_pools_asks_the_reserves_of_each_subscription_and_keeps_the_other_settings(
    joined: Home, person: Person
) -> None:
    login = joined.folder / "codex" / "auth.json"
    login.parent.mkdir()
    login.write_text("login", encoding="utf-8")
    joined.set_env("GEMINI_API_KEY", "key")
    data = joined.read()
    data |= {"claude": {"usage_source": "login", "reserve": {"five_hour": 0.25}}, "sentry": {"report_errors": False}}
    joined.write(data)
    person.answers = {
        "Which harnesses": (CLAUDE, CODEX, PI),
        "Claude Code's five-hour": ["101", "-1", "nan", "half", "30%"],
        "Codex's weekly": "12.5",
        "Codex's monthly": "20",
    }

    _run("runner", "configure")

    asked = {q.split("How much of ")[1].split(" window")[0]: d for q, d in person.offered.items() if "How much" in q}
    assert asked == {
        "Claude Code's five-hour": "25",
        "Claude Code's weekly": "5",
        "Codex's five-hour": "10",
        "Codex's weekly": "5",
        "Codex's monthly": "5",
    }
    assert person.refused == ["101", "-1", "nan", "half"]
    assert any("(25 pauses the runner at 75% used)" in q for q in person.asked)
    written = joined.read()
    assert written.pop("claude") == {"usage_source": "login", "reserve": {"five_hour": 0.3, "weekly": 0.05}}
    assert written.pop("codex") == {"reserve": {"five_hour": 0.1, "weekly": 0.125, "monthly": 0.2}}
    runner = {**data.pop("runner"), "harnesses": ["claude-code", "codex", "pi"]}
    assert written == {**{k: v for k, v in data.items() if k != "claude"}, "runner": runner}

    shown = [line for line in _run("runner", "status").splitlines() if line.startswith("Usage reserve")]
    assert shown == [
        "Usage reserve, Claude Code: 30% of the five-hour window, 5% of the weekly window",
        "Usage reserve, Codex: 10% of the five-hour window, 12.5% of the weekly window, 20% of the monthly window",
    ]


def test_a_harness_with_an_api_key_has_no_reserve(joined: Home, person: Person) -> None:
    joined.set_env("CLAUDE_CODE_OAUTH_TOKEN", None)
    joined.set_env("ANTHROPIC_API_KEY", "sk-ant-api")

    _run("runner", "configure")

    assert not any("How much" in q for q in person.asked)
    assert not {"claude", "codex"} & set(joined.read())
    assert "Usage reserve" not in _run("runner", "status")


def test_a_machine_never_asked_its_harnesses_has_those_it_signs_in_ticked(joined: Home, person: Person) -> None:
    data = joined.read()
    del data["runner"]["harnesses"]
    joined.write(data)
    joined.set_env("CODEX_API_KEY", "sk-own", joined.folder / "pools" / "acme.docker.env")

    _run("runner", "configure")

    assert person.offered["Which harnesses will it run?"] == [CLAUDE, CODEX]  # one for every pool, one for a pool alone


def test_a_pool_is_asked_how_it_runs_and_its_own_sign_in_which_wins_for_it_alone(joined: Home, person: Person) -> None:
    person.answers = {
        MENU: "acme/docker",
        "run tasks": "local",
        "Claude Code signs in for acme/docker": GIVE,
        "How does Claude": "api key",
        "ANTHROPIC_API_KEY (": "sk-ant-api",
    }

    _run("runner", "configure")

    assert not any("at once" in q or "Which harnesses" in q or q.startswith("Use this") for q in person.asked)
    assert [p.get("type") for p in joined.read()["runner"]["pools"]] == ["local", None]
    # the runner would sign in with the shared token before the pool's key: set empty there, it is not used
    assert _own(joined) == {"ANTHROPIC_API_KEY": "sk-ant-api", "CLAUDE_CODE_OAUTH_TOKEN": ""}
    assert joined.env()["CLAUDE_CODE_OAUTH_TOKEN"] == CLAUDE_TOKEN
    assert "ANTHROPIC_API_KEY" not in joined.env()


def test_removing_a_pools_own_sign_in_goes_back_to_the_shared_one(joined: Home, person: Person) -> None:
    own = joined.folder / "pools" / "acme.docker.env"
    for name, value in {"ANTHROPIC_API_KEY": "sk-ant-api", "CLAUDE_CODE_OAUTH_TOKEN": "", "DATABASE_URL": "x"}.items():
        joined.set_env(name, value, own)
    person.answers = {"its own: ANTHROPIC_API_KEY": REMOVE}

    _run("runner", "configure", "acme/docker")

    assert MENU not in person.asked  # the pool was named
    assert _own(joined) == {"DATABASE_URL": "x"}
    assert joined.env()["CLAUDE_CODE_OAUTH_TOKEN"] == CLAUDE_TOKEN


def test_removing_the_key_pi_shares_with_claude_code_gives_claude_code_the_shared_token_back(
    joined: Home, person: Person
) -> None:
    _runs_harnesses(joined, "claude-code", "pi")
    own = joined.folder / "pools" / "acme.docker.env"
    joined.set_env("ANTHROPIC_API_KEY", "sk-ant-api", own)
    joined.set_env("CLAUDE_CODE_OAUTH_TOKEN", "", own)
    person.answers = {f"{PI.name} signs in": REMOVE}

    _run("runner", "configure", "acme/docker")

    assert _own(joined) == {}


def test_a_pools_own_codex_key_wins_over_the_shared_login_until_it_is_removed(joined: Home, person: Person) -> None:
    _runs_harnesses(joined, "codex")
    shared = joined.folder / "codex" / "auth.json"
    shared.parent.mkdir()
    shared.write_text("login", encoding="utf-8")
    person.answers = {"Then:": [GIVE, REMOVE], "How does Codex": "api key", "CODEX_API_KEY (": "sk-own"}

    _run("runner", "configure", "acme/docker")
    assert _own(joined) == {"CODEX_API_KEY": "sk-own"}
    assert [held_login(pool, "codex/auth.json") for pool in ("acme/docker", "beta/box")] == [None, shared]

    _run("runner", "configure", "acme/docker")
    assert _own(joined) == {}
    assert held_login("acme/docker", "codex/auth.json") == shared


@pytest.mark.parametrize("replaced_by", ["env file", "shared key"])
def test_a_pool_whose_own_codex_key_is_replaced_uses_the_shared_login_again(
    joined: Home, person: Person, tmp_path: Path, replaced_by: str
) -> None:
    _runs_harnesses(joined, "codex")
    person.answers = {"Then:": GIVE, "How does Codex": "api key", "CODEX_API_KEY (": "sk-own"}
    _run("runner", "configure", "acme/docker")

    if replaced_by == "env file":
        env_file = tmp_path / "given.env"
        env_file.write_text("DATABASE_URL=x\n", encoding="utf-8")
        _run("runner", "configure", "acme/docker", "--env-file", str(env_file))
    else:
        person.answers = {
            "Which harnesses": (CODEX,),
            "Keep it?": False,
            "How does Codex": "api key",
            "CODEX_API_KEY (": "sk-shared",
            "Use this CODEX_API_KEY": True,
        }
        _run(*JOIN)
    assert "CODEX_API_KEY" not in _own(joined)

    shared = joined.folder / "codex" / "auth.json"  # made later, for every pool
    shared.parent.mkdir()
    shared.write_text("login", encoding="utf-8")
    assert held_login("acme/docker", "codex/auth.json") == shared


def test_a_pool_turned_local_is_offered_the_installs_it_lacks(
    joined: Home, person: Person, machine: dict[str, str | None], monkeypatch: pytest.MonkeyPatch
) -> None:
    _runs_harnesses(joined, "claude-code", "codex")
    machine["claude"] = "/bin/claude"
    installed: list[str] = []
    monkeypatch.setattr(harness_setup, "install", lambda h: installed.append(h.name) or True)
    person.answers = {"run tasks": "local"}

    _run("runner", "configure", "acme/docker")

    assert installed == ["Codex"]


def test_slots_alone_need_no_pool_and_no_terminal(joined: Home) -> None:
    before = joined.read()
    _run("runner", "configure", "--slots", "3")
    before["runner"]["slots"] = 3
    assert joined.read() == before


def test_a_pools_option_without_a_terminal_names_the_pools_to_choose_from(joined: Home) -> None:
    before = joined.read()
    output = _run("runner", "configure", "--type", "local", code=1)
    assert "acme/docker" in output
    assert "beta/box" in output
    assert joined.read() == before


def test_a_pools_option_with_several_pools_asks_which(joined: Home, person: Person) -> None:
    person.answers = {"Which pool?": "beta/box"}
    _run("runner", "configure", "--type", "local")
    assert person.asked == ["Which pool?"]
    assert [p.get("type") for p in joined.read()["runner"]["pools"]] == [None, "local"]
