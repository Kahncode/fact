import pytest

from tare import plugins, tools


class FakePlugin:
    languages = ("Rust",)
    name = "rust"

    def versions(self) -> dict[str, str]:
        return {"clippy": "1.2.3"}


def test_versions_record_every_plugins_tools(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(tools, "_program_version", lambda _name: "9.9")
    monkeypatch.setattr(plugins, "PLUGINS", (*plugins.PLUGINS, FakePlugin()))

    found = tools.versions()

    assert found["clippy"] == "1.2.3"
    assert {"complexipy", "vulture", "mccabe", "lizard", "scc", "jscpd", "git"} <= set(found)
