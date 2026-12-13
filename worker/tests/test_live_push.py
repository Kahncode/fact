"""`LiveOutput.push`: one file sent now, between ticks, and the API told, so the streams reading it wake at once."""

from pathlib import Path

import httpx
from fact.worker.live_output import LiveOutput
from fact.worker.scrubbed_output import ScrubbedCopy
from httpx import AsyncClient

BASE = "http://test"
LINE = b'{"event": "text_delta", "text": "Hel"}\n'


async def test_a_push_sends_the_file_now_and_says_so_only_when_it_grew(
    client: AsyncClient, run_id: str, tmp_path: Path
) -> None:
    key = f"runs/{run_id}/implement/1/events.jsonl"
    local = tmp_path / "events.jsonl"
    said: list[str] = []

    async def note(request: httpx.Request) -> None:
        if request.url.path.endswith("/artifact-writes"):
            said.append(request.content.decode())

    client.event_hooks["request"].append(note)
    live = LiveOutput(client, f"{BASE}/api/v1", {key: ScrubbedCopy(local, dict)}, interval=3600)
    await live.flush()  # the tick's first upload, an hour before its next
    local.write_bytes(LINE)

    assert await live.push(key)
    assert (await client.get(f"/api/v1/artifacts/{key}")).content == LINE  # not left to the next tick
    assert len(said) == 1
    assert not await live.push(key)  # nothing new: no upload, nothing said
    assert len(said) == 1
    local.write_bytes(LINE + b'{"event": "text_d')  # a line still being written waits for its end
    assert not await live.push(key)


async def test_a_retired_key_takes_no_push(client: AsyncClient, run_id: str, tmp_path: Path) -> None:
    """Once the final upload of a file went, a push never replaces it with what the live copy holds."""
    key = f"runs/{run_id}/implement/1/events.jsonl"
    local = tmp_path / "events.jsonl"
    live = LiveOutput(client, f"{BASE}/api/v1", {key: ScrubbedCopy(local, dict)}, interval=3600)
    await live.retire(key)
    local.write_bytes(LINE)

    assert not await live.push(key)
    assert (await client.get(f"/api/v1/artifacts/{key}")).status_code == httpx.codes.NOT_FOUND
