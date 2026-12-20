"""
A batch Claude Code session that takes a person's instructions while it runs (`FACT_HARNESS_STEERING`).

`claude -p` runs with stream-json input and the echo of each user message (`--input-format stream-json
--replay-user-messages`, as the live relay's): the prompt is its first user message, and stdin stays open. Each new
line of the instructions file (`fact.harness.protocol_io.Inbox`) is written to stdin as another user message; Claude
Code gives it to the agent at the earliest point it allows (once the tool calls in flight finish, else as the turn
that follows the current one), and says so by its echo (`isReplay`, same uuid) or by its uuid in a frame's
`user_message_uuids`: at the first of these the harness writes the `user` `message` event with its `steering_id`, the
runner's proof of delivery (`docs/research/2026-12-steering-a-running-agent.md`). Nothing is interrupted: no tool call
is cut short and the session keeps its work.

Stdin is closed at the first `result` with every instruction sent already acknowledged and no turn queued after it
(`queued_turn_count`), so `claude` ends as a batch one does (a wake for a background task included); an instruction
appended after that is never sent, and stays queued for the next session. A `result` with one still unacknowledged
waits for the turn it starts; if `claude` writes nothing more for `ECHO_WAIT_S`, stdin is closed anyway and that
instruction stays undelivered.
"""

import asyncio
import contextlib
import json
import time
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any

from fact.core.harness_protocol import HarnessRequest, MessageEvent, ProgressEvent, SteeringMessage
from fact.harness.claude_code.collector import ClaudeResult, Collector, parse_line
from fact.harness.claude_code.events import EventTranslator, is_partial
from fact.harness.claude_code.live_process import relay_argv
from fact.harness.process import Child
from fact.harness.protocol_io import Events, Inbox

INBOX_POLL_S = 1.0
ECHO_WAIT_S = 120.0  # after a `result`, for an instruction sent but not echoed to start its turn


def _queued_turns(result: dict[str, Any]) -> bool:
    """Whether a `result` says turns are queued after it (`queued_turn_count`): a message taken that starts its own."""
    count = result.get("queued_turn_count")
    return isinstance(count, int) and count > 0


def user_line(message_id: str, text: str) -> bytes:
    """Return one stream-json user message, as `claude --input-format stream-json` reads it."""
    message = {"type": "user", "uuid": message_id, "message": {"role": "user", "content": text}}
    return (json.dumps(message) + "\n").encode("utf-8")


class SteeredSession:
    """One batch `claude` reading further user messages from the instructions file; see the module's docstring."""

    def __init__(  # noqa: PLR0913 - the session's parts
        self,
        request: HarnessRequest,
        events: Events,
        inbox: Path,
        write_raw: Callable[[str], None],
        *,
        poll_s: float = INBOX_POLL_S,
        echo_wait_s: float = ECHO_WAIT_S,
    ) -> None:
        self._request, self._events, self._inbox = request, events, Inbox(inbox)
        self._write_raw = write_raw
        self._poll_s, self._echo_wait_s = poll_s, echo_wait_s
        self._sent: dict[str, SteeringMessage] = {}  # by uuid: sent, not echoed yet
        self._open = True
        self._awaiting = False  # a `result` came with instructions unechoed: the turn they start is due
        self._last_line = time.monotonic()
        self._child: Child | None = None

    async def run(self, argv: list[str], env: dict[str, str], cwd: Path) -> ClaudeResult:
        """Run `claude` to its end; `OSError` when it cannot start. Canceling it kills `claude`."""
        prompt_id = str(uuid.uuid4())
        child = await Child.start(
            relay_argv(argv), cwd, env, user_line(prompt_id, self._request.prompt), keep_open=True
        )
        self._child = child
        collector = Collector(fresh=not self._request.resume_session_id)
        translator = EventTranslator(collector)
        tasks = [asyncio.create_task(self._feed()), asyncio.create_task(self._watch())]
        try:
            async for line in child.stdout():
                self._last_line = time.monotonic()
                message = parse_line(line)
                if not is_partial(message):
                    self._write_raw(line)
                if message is None:
                    continue
                if self._is_echo(message):
                    continue
                self._folded(message)
                collector.add(message)
                for event in translator.events(message):
                    self._events.write(event)
                if message.get("type") == "result":
                    if self._sent or _queued_turns(message):
                        self._awaiting = bool(self._sent)
                    else:
                        self._close()
            code = await child.wait()
        except BaseException:
            child.kill()
            raise
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
        return collector.build(code, child.stderr_tail)

    def _is_echo(self, message: dict[str, Any]) -> bool:
        """Whether `message` is the echo of a user message fact sent; an instruction's says it was delivered."""
        if message.get("type") != "user" or not message.get("isReplay"):
            return False
        self._delivered(str(message.get("uuid")))
        return True

    def _folded(self, message: dict[str, Any]) -> None:
        """Deliver each instruction an assistant frame or a `result` says the turn holds (`user_message_uuids`)."""
        uuids = message.get("user_message_uuids")
        for each in uuids if isinstance(uuids, list) else []:
            self._delivered(str(each))

    def _delivered(self, message_id: str) -> None:
        sent = self._sent.pop(message_id, None)
        if sent is not None:
            self._awaiting = False
            self._events.write(MessageEvent(role="user", text=sent.text, steering_id=sent.id))

    def _close(self) -> None:
        if self._open and self._child is not None:
            self._open = False
            self._child.close_stdin()

    async def _feed(self) -> None:
        child = self._child
        assert child is not None  # noqa: S101
        while self._open:
            for each in self._inbox.new():
                if not self._open:
                    return
                message_id = str(uuid.uuid4())
                self._sent[message_id] = each  # before the write: a `result` meanwhile keeps stdin open for it
                if not await child.send(user_line(message_id, each.text)):
                    self._sent.pop(message_id, None)
                    return
                self._events.write(ProgressEvent(text=f"instruction {each.id} sent to the running session"))
            await asyncio.sleep(self._poll_s)

    async def _watch(self) -> None:
        """Close stdin when, after a `result`, the turn an unechoed instruction starts does not come."""
        while self._open:
            await asyncio.sleep(min(self._poll_s, self._echo_wait_s))
            if self._awaiting and self._sent and time.monotonic() - self._last_line > self._echo_wait_s:
                with contextlib.suppress(Exception):
                    self._events.write(ProgressEvent(text="no echo of the instructions sent: closing the session"))
                self._close()
