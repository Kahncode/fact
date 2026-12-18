"""The `fact-diagnose` skill's script reads each factory with that factory's own credential, and no other host with any."""

import importlib.util
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / ".claude" / "skills" / "fact-diagnose" / "diagnose.py"
SPEC = importlib.util.spec_from_file_location("fact_diagnose", SCRIPT)
assert SPEC is not None
assert SPEC.loader is not None
diagnose = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(diagnose)


@pytest.mark.parametrize(
    ("api", "expected"),
    [
        ("https://app.sofact.dev", "hosted"),
        ("http://127.0.0.1:8000", "local"),
        ("http://localhost:8000", "local"),
        ("http://app.sofact.dev", None),
        ("https://app.sofact.dev.example.com", None),
        ("https://app.sofact.dev@example.com", None),
        ("https://example.com", None),
    ],
)
def test_a_credential_goes_to_its_own_factory_alone(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, api: str, expected: str | None
) -> None:
    monkeypatch.setenv("FACT_API_TOKEN", "hosted")
    (tmp_path / "local-token").write_text("local", encoding="utf-8")
    assert diagnose.credential(api, tmp_path) == expected


@pytest.mark.parametrize(
    ("target", "api", "parsed"),
    [
        ("https://app.sofact.dev/projects/jess/settings", "https://app.sofact.dev", ("jess", "project", "jess")),
        ("https://app.sofact.dev/projects/jess/runs/ab12", "https://app.sofact.dev", ("jess", "run", "ab12")),
        ("http://localhost:5173/projects/jess", "http://127.0.0.1:8000", ("jess", "project", "jess")),
        ("https://example.com/projects/jess", "http://127.0.0.1:8000", ("jess", "project", "jess")),
    ],
)
def test_a_link_names_its_factory_and_what_to_show(
    monkeypatch: pytest.MonkeyPatch, target: str, api: str, parsed: tuple[str, str, str]
) -> None:
    monkeypatch.delenv("FACT_API_URL", raising=False)
    assert diagnose.api_of(target) == api
    assert diagnose.parse_target(target) == parsed
