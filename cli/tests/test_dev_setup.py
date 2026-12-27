"""What `fact dev` finds, asks and refuses before it starts anything (`fact.cli.dev_setup`)."""

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
import typer
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.serialization import Encoding, NoEncryption, PrivateFormat
from dotenv import dotenv_values
from fact.cli import dev_setup, prompts
from fact.cli.dev_setup import set_up, with_temporal
from fact.core import temporal_cli
from fact.core.settings import Settings


class Person:
    """Answers each question by a word of it (texts: one after the other, until one is taken), else its default."""

    def __init__(self) -> None:
        self.answers: dict[str, Any] = {}
        self.asked: dict[str, Any] = {}  # each question's default
        self.refused: list[str] = []

    def _answer(self, question: str, default: Any) -> Any:  # noqa: ANN401 - whatever the question is for
        self.asked[question] = default
        return next((a for words, a in self.answers.items() if words in question), default)

    def say(self, line: str) -> None: ...

    def confirm(self, question: str, *, default: bool = True) -> bool:
        return self._answer(question, default)

    def text(self, question: str, default: str, problem: Callable[[str], str]) -> str:
        answer = self._answer(question, default)
        for typed in answer if isinstance(answer, list) else [answer]:
            if not (why := problem(typed)):
                return typed
            self.refused.append(why)
        raise AssertionError(self.refused)


@pytest.fixture
def person(monkeypatch: pytest.MonkeyPatch) -> Person:
    found = Person()
    monkeypatch.setattr(dev_setup, "PROMPTS", lambda: found)
    monkeypatch.setattr(prompts, "interactive", lambda: True)
    return found


@pytest.fixture(autouse=True)
def tools(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, settings: Settings) -> Path:
    """Give an empty `~/.fact/tools`, and a `PATH` with every tool but `temporal`."""
    settings.data_dir.mkdir()
    folder = tmp_path / "tools"
    monkeypatch.setattr(dev_setup, "tools_dir", lambda: folder)
    monkeypatch.setattr(dev_setup.shutil, "which", lambda name: None if name == "temporal" else name)
    monkeypatch.setattr(temporal_cli, "install", _put)
    for name in ("FACT_GITHUB_APP_ID", "FACT_GITHUB_APP_PRIVATE_KEY_PATH", "FACT_GITHUB_APP_PRIVATE_KEY"):
        monkeypatch.delenv(name, raising=False)
    return folder


def _put(root: Path) -> Path:
    """Stand in for the pinned release's download."""
    path = temporal_cli.installed_path(root)
    path.parent.mkdir(parents=True)
    path.write_bytes(b"")
    return path


@pytest.fixture(scope="module")
def pem() -> bytes:
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    return key.private_bytes(Encoding.PEM, PrivateFormat.TraditionalOpenSSL, NoEncryption())


def test_the_pinned_temporal_is_used_when_the_path_has_none_and_offered_when_there_is_none(
    settings: Settings, tools: Path, person: Person
) -> None:
    installed = set_up(settings, configure=False)
    assert Path(installed) == temporal_cli.installed_path(tools)
    assert any("Install" in question for question in person.asked)

    person.asked.clear()
    assert set_up(settings, configure=False) == installed
    assert person.asked == {}  # there now; the App was left for later
    # a pin's `fact dev`, which may pin another version, finds the one its launcher starts
    assert with_temporal({"PATH": "bin"}, installed)["PATH"].endswith(str(Path(installed).parent))


def test_without_a_terminal_a_missing_temporal_stops_it_naming_the_fix(
    settings: Settings, capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(typer.Exit):
        set_up(settings, configure=True)
    assert "scripts/install_tools.py temporal-cli" in capsys.readouterr().err


@pytest.mark.usefixtures("person")
def test_the_app_left_for_later_is_said_at_each_start_and_not_asked_again(
    settings: Settings, person: Person, capsys: pytest.CaptureFixture[str]
) -> None:
    for asked in (True, False):
        person.asked.clear()
        set_up(settings, configure=False)
        assert any("App" in question for question in person.asked) is asked
        assert capsys.readouterr().out.count("fact dev --configure") == 1


def test_the_app_is_saved_once_its_key_loads_and_asked_again_only_by_configure(
    settings: Settings, tmp_path: Path, person: Person, pem: bytes, capsys: pytest.CaptureFixture[str]
) -> None:
    key, broken = tmp_path / "the app's #1 key.pem", tmp_path / "broken.pem"
    key.write_bytes(pem)
    broken.write_text("not a key", encoding="utf-8")
    (tmp_path / ".env").write_text("# mine\nOTHER=1\n", encoding="utf-8")
    pin = settings.pinned_dir / "factory" / ("a" * 40)
    pin.mkdir(parents=True)
    (pin / "pyproject.toml").touch()
    person.answers = {"ID": "12", "private key": [str(tmp_path / "none.pem"), str(broken), str(key)]}

    set_up(settings, configure=False)

    assert "cannot read" in person.refused[0]
    assert "not a valid RSA PEM key" in person.refused[1]
    saved = {"OTHER": "1", "FACT_GITHUB_APP_ID": "12", "FACT_GITHUB_APP_PRIVATE_KEY_PATH": str(key)}
    assert dotenv_values(tmp_path / ".env") == dotenv_values(pin / ".env") == saved
    assert (tmp_path / ".env").read_text(encoding="utf-8").startswith("# mine\n")

    person.answers, person.asked = {}, {}
    set_up(Settings(), configure=False)
    assert person.asked == {}
    set_up(Settings(), configure=True)
    assert list(person.asked.values()) == ["12", str(key)]  # what is set, as the defaults
    assert dotenv_values(tmp_path / ".env") == saved
    assert "No GitHub" not in capsys.readouterr().out
