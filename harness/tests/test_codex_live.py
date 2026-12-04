"""
`fact-harness codex` with the real `codex` CLI against a local stand-in for the OpenAI Responses API.

Skipped where `codex` is not on PATH (`npm install --global @openai/codex`; fact's stock light image has it). It is what
`codex()`'s `resume` capability rests on: a session whose only file is put back in a fresh workspace resumes with its
context. It also checks a refused key and a usage limit as Codex itself reports them.
"""

import json
import shutil
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, ClassVar

import pytest
from fact.core.harness_protocol import HarnessRequest, HarnessResult
from fact.harness.codex.adapter import run_codex
from fact.harness.protocol_io import Events

CODEX = shutil.which("codex")
pytestmark = pytest.mark.skipif(CODEX is None, reason="codex is not on PATH")
SCHEMA = {
    "type": "object",
    "properties": {"status": {"type": "string"}, "summary": {"type": "string"}, "question": {"type": "string"}},
    "required": ["status", "summary"],
}
REFUSALS = {
    "unauthorized": (401, {"error": {"message": "Incorrect API key provided", "code": "invalid_api_key"}}),
    "limited": (429, {"error": {"type": "usage_limit_reached", "message": "The usage limit has been reached"}}),
}


class _Responses(BaseHTTPRequestHandler):
    """Answers each request with the number of user messages the model was sent, as the structured answer."""

    mode: ClassVar[str] = "ok"

    def log_message(self, *_: object) -> None:
        pass

    def _send(self, status: int, content_type: str, body: bytes) -> None:
        self.send_response(status)
        self.send_header("content-type", content_type)
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self) -> None:
        request = json.loads(self.rfile.read(int(self.headers.get("content-length") or 0)) or b"{}")
        if self.mode in REFUSALS:
            status, error = REFUSALS[self.mode]
            self._send(status, "application/json", json.dumps(error).encode())
            return
        users = sum(1 for i in request.get("input", []) if i.get("role") == "user")
        text = json.dumps({"status": "done", "summary": f"{users} user messages"})
        usage = {
            "input_tokens": 100,
            "input_tokens_details": {"cached_tokens": 40},
            "output_tokens": 20,
            "total_tokens": 120,
        }
        events = [
            {"type": "response.created", "response": {"id": "r"}},
            {
                "type": "response.output_item.done",
                "item": {"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": text}]},
            },
            {"type": "response.completed", "response": {"id": "r", "usage": usage}},
        ]
        body = "".join(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n" for e in events).encode()
        self._send(200, "text/event-stream", body)


def put_back_alone(saved: str, workspace: Path) -> None:
    """Tear the workspace down and put the session's file back at its path, alone in a fresh home (a long wait)."""
    kept = Path(saved).read_bytes()
    shutil.rmtree(workspace)
    workspace.mkdir()
    Path(saved).parent.mkdir(parents=True)
    Path(saved).write_bytes(kept)


@pytest.fixture
def api() -> Iterator[str]:
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Responses)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}/v1"
    server.shutdown()
    _Responses.mode = "ok"


async def _session(api: str, cwd: Path, **request: Any) -> HarnessResult:  # noqa: ANN401
    provider = (
        f'model_providers.stand_in={{name="stand-in",base_url="{api}",env_key="CODEX_API_KEY",wire_api="responses",'
        "request_max_retries=0,stream_max_retries=0}"
    )
    arguments = ["-c", provider, "-c", 'model_provider="stand_in"']
    events = Events((cwd.parent / "events.jsonl").open("a", encoding="utf-8"))
    try:
        harness_request = HarnessRequest(
            prompt="go", answer_schema=SCHEMA, model="gpt-5", arguments=arguments, isolation="container", **request
        )
        return await run_codex(harness_request, events, [str(CODEX)], cwd)
    finally:
        events.close()


@pytest.fixture
def workspace(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("CODEX_API_KEY", "sk-stand-in")
    (tmp_path / "ws").mkdir()
    return tmp_path / "ws"


@pytest.mark.timeout(120)
async def test_a_session_saved_alone_resumes_with_its_context_in_a_fresh_workspace(api: str, workspace: Path) -> None:
    first = await _session(api, workspace)
    assert (first.end, first.answer) == ("answered", {"status": "done", "summary": "2 user messages"}), first
    assert (first.usage.tokens_in, first.usage.cost_usd, first.usage.turns) == (100, None, 1)
    (saved,) = first.session_files
    put_back_alone(saved, workspace)

    resumed = await _session(api, workspace, resume_session_id=first.session_id)

    assert (resumed.end, resumed.session_id) == ("answered", first.session_id), resumed
    # Codex's context message and the first prompt came back with it
    assert resumed.answer == {"status": "done", "summary": "3 user messages"}


@pytest.mark.timeout(120)
@pytest.mark.parametrize(("mode", "end"), [("unauthorized", "credential_error"), ("limited", "rate_limited")])
async def test_a_refused_key_and_a_usage_limit_end_the_session_as_such(
    api: str, workspace: Path, mode: str, end: str
) -> None:
    _Responses.mode = mode
    result = await _session(api, workspace)
    assert result.end == end, result
