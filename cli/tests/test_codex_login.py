"""Codex signed in with a ChatGPT plan by `fact runner join` and `configure`: `codex login` stubbed, its file real."""

# ruff: noqa: F811 - the tests take the fixtures imported from runner_home_fakes by name

from collections.abc import Mapping, Sequence
from pathlib import Path

import pytest
from fact.cli import harness_setup
from fact.cli.harness_setup import CODEX
from runner_home_fakes import (
    StandInApi,
    api,  # noqa: F401 - fixture
    home,  # noqa: F401 - fixture
    service,  # noqa: F401 - fixture
)
from runner_join_fakes import JOIN, Person, _run, machine, person  # noqa: F401 - fixtures


class CodexLogin:
    """`codex login --device-auth`: writes `auth.json` in the Codex home it is given, unless the person gives up."""

    def __init__(self) -> None:
        self.homes: list[Path] = []
        self.argv: list[list[str]] = []
        self.gives_up = False

    def __call__(self, argv: Sequence[str], env: Mapping[str, str] | None = None) -> int:
        self.argv.append(list(argv))
        codex_home = Path((env or {})["CODEX_HOME"])
        assert codex_home.is_dir()  # Codex refuses one that is not there
        self.homes.append(codex_home)
        if self.gives_up:
            return 1
        (codex_home / "auth.json").write_text(f"login {len(self.homes)}", encoding="utf-8")
        return 0


@pytest.fixture
def codex(machine: dict[str, str | None], person: Person, monkeypatch: pytest.MonkeyPatch) -> CodexLogin:
    machine["codex"] = "/bin/codex"
    person.answers = {"Which harnesses": [[CODEX], [CODEX]], "How does Codex sign in?": "subscription"}
    found = CodexLogin()
    monkeypatch.setattr(harness_setup, "RUN", found)
    return found


@pytest.mark.usefixtures("api", "service")
def test_join_signs_codex_in_with_a_device_code_in_the_runner_home(
    home: Path, person: Person, codex: CodexLogin
) -> None:
    _run(*JOIN)

    assert codex.argv == [["/bin/codex", "login", "--device-auth"]]
    (used,) = codex.homes
    assert used.is_relative_to(home)
    assert (home / "codex" / "auth.json").read_text(encoding="utf-8") == "login 1"
    assert [p.name for p in (home / "codex").iterdir()] == ["auth.json"]  # nothing else a session would read
    assert not used.exists()
    assert any("device code" in told for told in person.told)
    assert not any("hidden" in question for question in person.asked)  # no key


@pytest.mark.usefixtures("api", "service")
def test_a_login_for_one_pool_is_beside_its_env_file_and_one_for_all_replaces_it(
    home: Path, person: Person, codex: CodexLogin
) -> None:
    own, shared = home / "pools" / "acme.docker" / "codex" / "auth.json", home / "codex" / "auth.json"
    person.answers["Use this Codex login"] = [False, True]
    person.answers["Keep it?"] = False

    _run(*JOIN)
    assert (own.is_file(), shared.exists()) == (True, False)

    _run("runner", "configure")
    assert (own.exists(), shared.read_text(encoding="utf-8")) == (False, "login 2")
    assert len(codex.homes) == 2  # noqa: PLR2004


@pytest.mark.usefixtures("api", "service")
def test_a_login_given_up_keeps_the_one_before(home: Path, person: Person, codex: CodexLogin) -> None:
    _run(*JOIN)
    codex.gives_up = True
    person.answers["Keep it?"] = False
    _run("runner", "configure")
    assert (home / "codex" / "auth.json").read_text(encoding="utf-8") == "login 1"


@pytest.mark.usefixtures("service")
def test_an_api_key_takes_the_place_of_the_login_that_would_win_over_it(
    home: Path, api: StandInApi, person: Person, codex: CodexLogin
) -> None:
    _run(*JOIN)
    api.secrets["acme"] = ["CODEX_API_KEY"]
    person.answers |= {"How does Codex sign in?": "key", "CODEX_API_KEY (": "sk-key"}
    _run("runner", "configure")
    assert not (home / "codex" / "auth.json").exists()
    assert "CODEX_API_KEY=sk-key" in (home / ".env").read_text(encoding="utf-8")
    assert len(codex.homes) == 1
