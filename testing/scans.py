"""
The scans for secrets (`fact.core.secrets`) in the tests: real only where a test asks, with a betterleaks installed ahead.

A pytest plugin of the root `conftest.py`.
"""

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fact.core import betterleaks, secrets
from fact.core.release_download import tools_dir

# Where the tests find betterleaks when no image installed it: CI installs it here before the tests
# (`python -I scripts/install_tools.py`), and so can a developer, once.
TEST_TOOLS = tools_dir()


def _preinstalled_betterleaks() -> Path:
    platform = betterleaks.host_platform()
    executable = "betterleaks.exe" if platform.startswith("windows") else "betterleaks"
    for root in (betterleaks.PREINSTALLED, TEST_TOOLS):
        path = betterleaks.install_dir(root, platform) / executable
        if path.is_file():
            return path
    msg = (
        f"betterleaks {betterleaks.VERSION} is not installed for the tests, which never download it:"
        " run `uv run --no-project python -I scripts/install_tools.py` once"
    )
    raise betterleaks.BetterleaksError(msg)


_scan_with_betterleaks = secrets._run_betterleaks  # noqa: SLF001


def _find_nothing(_data: bytes) -> list[dict[str, Any]]:
    return []


@pytest.hookimpl(tryfirst=True)
def pytest_runtest_setup(item: pytest.Item) -> None:
    """
    Scan with the real betterleaks only in a test marked `real_betterleaks`; elsewhere it finds nothing.

    Every text the app stores is scanned, a process each time: a third of the API tests' CPU went there. The held
    secrets are still scrubbed. A hook rather than a fixture, so the module fixtures of a marked test scan too.
    """
    real = item.get_closest_marker("real_betterleaks") is not None
    secrets._run_betterleaks = _scan_with_betterleaks if real else _find_nothing  # noqa: SLF001


@pytest.fixture(autouse=True, scope="session")
def _preinstalled_betterleaks_only() -> Iterator[None]:
    """
    Scan with the betterleaks an image installed (`/opt/fact/tools`, fact's sandbox) or CI did (`~/.fact/tools`), never a download.

    Network is localhost fakes only (the testing guide): a scan without either fails, saying how to install it.
    """
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(secrets, "_binary", _preinstalled_betterleaks)
        yield
