"""
Who a step's live uploads tell, and how often they go.

`LiveOutput.push` sends one file now, between ticks; every upload is told to the API, so the streams reading the file
wake at once, and the API's answer (someone follows the step, or not) sets the pace of the next ones.
"""

import json
from pathlib import Path

import httpx
from fact.worker.live_output import IDLE_TICKS, LiveOutput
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
    said.clear()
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


class FakeApi:
    """Presigns, takes uploads and notices, and answers a notice with whether someone follows the step."""

    def __init__(self) -> None:
        self.answer = httpx.Response(200, json={"followed": False})
        self.calls: list[tuple[str, str]] = []  # what happened to which file, in order

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if request.method == "PUT":
            self.calls.append(("uploaded", request.url.path.lstrip("/")))
            return httpx.Response(200)
        key = json.loads(request.content)["key"]
        if request.url.path.endswith("/artifact-writes"):
            self.calls.append(("told", key))
            return self.answer
        return httpx.Response(200, json={"url": f"http://storage/{key}"})


async def test_live_uploads_are_told_to_the_api_and_go_slowly_unless_followed_or_in_an_interactive_turn(
    tmp_path: Path,
) -> None:
    api, now, log, events = FakeApi(), [0.0], "runs/r/implement/1/output.log", "runs/r/implement/1/events.jsonl"
    local = tmp_path / "output.log"
    files = {log: ScrubbedCopy(local, dict), events: ScrubbedCopy(tmp_path / "events.jsonl", dict)}

    async with AsyncClient(transport=httpx.MockTransport(api)) as http:
        live = LiveOutput(http, f"{BASE}/api/v1", files, interval=1, clock=lambda: now[0])

        async def seconds_to_next_upload() -> int:
            """Add a line, then tick each second until the log went; the notice follows its upload."""
            api.calls.clear()
            with local.open("ab") as f:
                f.write(b"line\n")
            start = now[0]
            while not api.calls:
                now[0] += 1
                await live.flush()
                assert now[0] - start <= IDLE_TICKS
            assert api.calls == [("uploaded", log), ("told", log)]
            return int(now[0] - start)

        await live.flush()  # the first, empty uploads go at once
        assert await seconds_to_next_upload() == IDLE_TICKS
        api.answer = httpx.Response(200, json={"followed": True})
        assert await seconds_to_next_upload() == IDLE_TICKS  # its answer says someone came
        assert await seconds_to_next_upload() == 1
        api.answer = httpx.Response(503)  # the API did not say: the slow pace
        assert await seconds_to_next_upload() == 1
        assert await seconds_to_next_upload() == IDLE_TICKS
        await live.push(events)  # an interactive turn: a person reads it, whatever the API says
        assert await seconds_to_next_upload() == 1
