"""`scripts/agents_size.py` fails when the root `AGENTS.md` is over 32 KiB, counted in bytes."""

import subprocess
import sys
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "agents_size.py"


def run(root: Path) -> subprocess.CompletedProcess[str]:
    command = [sys.executable, str(SCRIPT), "--root", str(root)]
    return subprocess.run(command, capture_output=True, text=True, check=False, timeout=30)  # noqa: S603


def test_the_repository_agents_md_is_within_the_limit() -> None:
    result = run(SCRIPT.parents[1])
    assert (result.returncode, result.stdout, result.stderr) == (0, "", "")


def test_exactly_32_kib_passes(tmp_path: Path) -> None:
    (tmp_path / "AGENTS.md").write_bytes(b"x" * 32768)
    assert run(tmp_path).returncode == 0


def test_one_byte_over_fails_with_its_size(tmp_path: Path) -> None:
    # bytes, not characters: 16,385 two-byte characters are 32,770 bytes
    (tmp_path / "AGENTS.md").write_text("é" * 16385, encoding="utf-8", newline="\n")
    result = run(tmp_path)
    assert result.returncode == 1
    assert result.stderr.strip() == "AGENTS.md: 32770 bytes (limit 32768)"
