"""Which Temporal server binary the shared helper hands temporalio: the sandbox image's when present, else none."""

from pathlib import Path

import pytest
import temporal_server
from temporalio.testing import WorkflowEnvironment

STARTS = {  # helper, the binary it looks for, the temporalio option it fills
    "time_skipping": (temporal_server.start_time_skipping, "TEST_SERVER", "test_server_existing_path"),
    "local": (temporal_server.start_local, "DEV_SERVER", "dev_server_existing_path"),
}


@pytest.mark.parametrize("present", [True, False], ids=["baked", "missing"])
@pytest.mark.parametrize("kind", STARTS)
async def test_uses_the_baked_binary_else_lets_temporalio_download(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    kind: str,
    present: bool,  # noqa: FBT001
) -> None:
    start, binary, option = STARTS[kind]
    path = tmp_path / "server"
    if present:
        path.write_bytes(b"")
    monkeypatch.setattr(temporal_server, binary, path)
    seen: dict[str, object] = {}

    async def fake_start(**options: object) -> None:
        seen.update(options)

    monkeypatch.setattr(WorkflowEnvironment, "start_time_skipping", fake_start)
    monkeypatch.setattr(WorkflowEnvironment, "start_local", fake_start)
    await start()
    assert seen[option] == (str(path) if present else None)  # None: temporalio downloads its default version


async def test_a_dev_server_the_caller_names_wins(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    baked = tmp_path / "temporal"
    baked.write_bytes(b"")
    monkeypatch.setattr(temporal_server, "DEV_SERVER", baked)
    seen: dict[str, object] = {}

    async def fake_start(**options: object) -> None:
        seen.update(options)

    monkeypatch.setattr(WorkflowEnvironment, "start_local", fake_start)
    await temporal_server.start_local(dev_server_existing_path="/usr/bin/temporal")
    assert seen["dev_server_existing_path"] == "/usr/bin/temporal"
