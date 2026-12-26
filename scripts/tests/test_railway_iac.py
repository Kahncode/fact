"""`.railway/railway.py` leaves no way into `temporal-ui` but the Cloudflare Tunnel, read without Railway or its SDK."""

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

import pytest

IAC = Path(__file__).resolve().parents[2] / ".railway" / "railway.py"
PRESERVED = "<preserved>"


class Env:
    """A railway-sdk node's variables: any name, by item or attribute, is a reference."""

    def __getitem__(self, name: str) -> str:
        """Return a reference to `name`."""
        return f"<{name}>"

    def __getattr__(self, name: str) -> str:
        """Return a reference to `name`."""
        return self[name]


class Node:
    def __init__(self, name: str, **config: object) -> None:
        self.name = name
        self.config = config
        self.env = Env()


def fake_sdk() -> ModuleType:
    sdk = ModuleType("railway_sdk")
    sdk.define_railway = lambda function: function
    sdk.postgres = Node
    sdk.volume = lambda name, _options: Node(name)
    sdk.service = Node
    sdk.preserve = lambda: PRESERVED
    sdk.project = lambda _name, resources: {node.name: node for node in resources}
    return sdk


@pytest.fixture
def iac(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    monkeypatch.setitem(sys.modules, "railway_sdk", fake_sdk())
    spec = importlib.util.spec_from_file_location("railway_iac", IAC)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def services(iac: ModuleType) -> dict[str, Node]:
    return iac.main()


@pytest.mark.parametrize("name", ["temporal-ui", "cloudflared"])
def test_only_the_tunnel_reaches_the_temporal_ui(services: dict[str, Node], name: str) -> None:
    config = services[name].config
    assert not config.get("domains")
    assert not config.get("tcp")


def test_the_tunnel_token_is_set_in_railway_only(services: dict[str, Node]) -> None:
    assert services["cloudflared"].config["env"]["TUNNEL_TOKEN"] == PRESERVED


def test_a_new_service_deploys_from_main_only_when_its_image_changes(iac: ModuleType) -> None:
    config = iac.from_repository("docker/new.Dockerfile", first_deploy=True)
    assert config["source"]["branch"] == "main"
    assert config["source"]["checkSuites"] is True
    assert config["build"]["watchPatterns"] == [config["build"]["dockerfilePath"]]


@pytest.mark.parametrize("name", ["api", "sync", "temporal", "temporal-ui", "cloudflared"])
def test_a_service_railway_has_names_no_branch(services: dict[str, Node], name: str) -> None:
    assert "branch" not in services[name].config["source"]
    assert "watchPatterns" not in services[name].config["build"]
