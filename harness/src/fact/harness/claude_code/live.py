"""
A live Claude Code session: one `claude` kept alive between an interactive step's turns, and a turn sent to it.

A request with `keep_alive_s` (`fact.core.harness_protocol.HarnessRequest`) runs its turn here instead of in a batch
`claude -p`. The harness looks for the session's live process (`fact.core.live_sessions`: its record names a pid, a
port on `127.0.0.1` and a token) and, when it is there, of the same launch (`fingerprint`) and younger than
`MAX_AGE_S`, sends it the turn; otherwise it asks the process the record names to stop (`request_stop`, which ends
nothing that does not hold the record's token), removes the record and starts a new one, `--resume`-ing the saved
session as a batch turn would: the live process is only a speed cache.

The live process is a relay (`fact.harness.claude_code.live_relay`, started by `live_launch`): it holds `claude` between
turns and listens for one turn at a time. Its records are under the workspace root; its `claude` runs in the request's
working directory, which is part of the launch's fingerprint.

The request's instructions and answer schema are not on a live `claude`'s command line: the first turn a process takes
gives them in Claude Code's `initialize` request (`setup`, their hash, then names the process in its records), and a
later turn with other ones does not reach it. Its answer lists the commands, reported as a `commands` event. So a chat prepared ahead of its first message (`prepare_live`, a request
with `prepare`) starts its `claude` before its instructions exist, recorded as `prepared.json`; the first turn of the
same launch takes it (`Turn.prepared`).

The harness reads the relayed lines exactly as a batch `claude`'s stdout (raw transcript, events, `Collector`), from
the echo of its own message (`isReplay`, same uuid) to the first `result` after it.
"""

import asyncio
import sys
import uuid
from collections.abc import Mapping, Sequence
from pathlib import Path

from fact.core.harness_commands import CommandsEvent
from fact.core.harness_protocol import HarnessRequest, HarnessResult, ProgressEvent
from fact.core.live_sessions import prepared_record, read_record, session_record, write_record
from fact.harness.claude_code import sessions
from fact.harness.claude_code.collector import Collector, parse_line, protocol_result
from fact.harness.claude_code.commands import initialize_answer, reported
from fact.harness.claude_code.events import EventTranslator, is_partial
from fact.harness.claude_code.live_process import (
    Turn,
    control_fields,
    fingerprint,
    forget,
    initialize,
    open_turn,
    setup_of,
    start,
    takes,
)
from fact.harness.process import lines
from fact.harness.protocol_io import Events
from fact.harness.stopping import on_stop


async def _reach(  # noqa: PLR0913 - the turn's parts
    request: HarnessRequest, events: Events, argv: Sequence[str], env: Mapping[str, str], *, root: Path, cwd: Path
) -> Turn | str:
    """Send the turn to the session's live process, else to a prepared one, else to a new one; the open turn, or why not."""
    print_, setup = fingerprint(argv, env, cwd), setup_of(initialize(request))
    message_id = str(uuid.uuid4())
    sid = request.resume_session_id
    found = read_record(session_record(root, sid)) if sid else None
    if found is not None:
        fresh = takes(found, print_, setup)
        turn = await open_turn(found, request, message_id) if fresh else None
        if turn is not None:
            events.write(ProgressEvent(text=f"live session {sid}: its claude (relay pid {found.pid}) takes the turn"))
            turn.reused = True
            return turn
        why = "another launch or too old" if not fresh else "gone or busy"
        events.write(ProgressEvent(text=f"live session {sid}: {why}; resuming it in a new claude"))
        await asyncio.to_thread(forget, root, found)
    if (turn := await _take_prepared(request, events, print_, message_id, root=root)) is not None:
        return turn
    if sid:
        config = sessions.config_dir(root, in_container=request.isolation == "container")
        sessions.put_in_place(config, cwd, sid)
    started = await start(argv, env, request, print_, root=root, cwd=cwd)
    if isinstance(started, str):
        return started
    turn = await open_turn(started, request, message_id)
    if turn is None:
        await asyncio.to_thread(forget, root, started)
        return "the live session's relay started but refused the turn"
    events.write(ProgressEvent(text=f"live session: a new claude (relay pid {started.pid}) takes the turn"))
    return turn


async def _take_prepared(
    request: HarnessRequest, events: Events, print_: str, message_id: str, *, root: Path
) -> Turn | None:
    """
    Send the turn to the process a prepared session started, when it is of this launch and session; else stop it.

    Its record goes either way: a prepared process takes one turn, the first.
    """
    path = prepared_record(root)
    found = read_record(path)
    if found is None:
        return None
    path.unlink(missing_ok=True)
    ours = found.session_id == request.resume_session_id and found.setup is None
    turn = await open_turn(found, request, message_id) if ours and takes(found, print_, "") else None
    if turn is None:
        events.write(ProgressEvent(text="prepared session: another launch, gone or too old; not taken"))
        await asyncio.to_thread(forget, root, found)
        return None
    events.write(ProgressEvent(text=f"prepared session: its claude (relay pid {found.pid}) takes the turn"))
    turn.reused = turn.prepared = True
    return turn


async def prepare_live(  # noqa: PLR0913 - the launch's parts
    request: HarnessRequest, events: Events, argv: Sequence[str], env: Mapping[str, str], *, root: Path, cwd: Path
) -> HarnessResult:
    """
    Start the session's live `claude` ahead of its first turn (`HarnessRequest.prepare`) and record it as prepared.

    It resumes `resume_session_id` (a draft's, put in place first), sends no message and lives `keep_alive_s` without
    a turn. A process prepared before is stopped first: one prepared process per workspace.
    """
    print_ = fingerprint(argv, env, cwd)
    if (earlier := read_record(prepared_record(root))) is not None:
        await asyncio.to_thread(forget, root, earlier)
    sid = request.resume_session_id
    if sid:
        sessions.put_in_place(sessions.config_dir(root, in_container=request.isolation == "container"), cwd, sid)
    started = await start(argv, env, request, print_, root=root, cwd=cwd)
    if isinstance(started, str):
        return HarnessResult(end="error", final_message=started)
    write_record(prepared_record(root), started.model_copy(update={"session_id": sid}))
    events.write(ProgressEvent(text=f"prepared session: claude started (relay pid {started.pid})"))
    return HarnessResult(end="answered", session_id=sid, live_reused=False, detail="prepared")


def _write_raw(line: str) -> None:
    sys.stdout.buffer.write(line.encode("utf-8") + b"\n")
    sys.stdout.buffer.flush()


async def _read_turn(turn: Turn, collector: Collector, events: Events) -> tuple[int, str]:
    """
    Read the relayed lines as a batch `claude`'s stdout, from the echo of the turn's message to its `result`.

    Return the exit code and stderr to build the result with: 0 at the `result`, `claude`'s own when it exited first.
    """
    translator = EventTranslator(collector)
    echoed = False
    async for line in lines(turn.reader):
        if (control := control_fields(line)) is not None:
            if "exited" in control:  # `claude` exited before the turn's result
                return int(control.get("exited") or -1), str(control.get("stderr") or "")
            continue
        message = parse_line(line)
        if (listed := initialize_answer(message)) is not None:  # the answer to `initialize`: its commands
            events.write(CommandsEvent(commands=reported(listed)))
            continue
        if not is_partial(message):
            _write_raw(line)
        echoed = echoed or (message is not None and turn.is_echo(message))
        if message is not None and not echoed:  # the `init` of the turn comes before its echo
            collector.take_init(message)
        if message is None or not echoed:  # what came before the echo of this turn's message is not this turn's
            continue
        collector.add(message)
        for event in translator.events(message):
            events.write(event)
        if message.get("type") == "result":
            return 0, ""
    return -1, "the live session's relay closed the turn before its result"


async def run_live_turn(  # noqa: PLR0913 - the turn's parts
    request: HarnessRequest,
    events: Events,
    argv: Sequence[str],
    env: Mapping[str, str],
    *,
    root: Path,
    cwd: Path,
    config: Path,
) -> HarnessResult:
    """
    Run one turn through the session's live `claude` (started when there is none) and return its result.

    `root` is the workspace root, which holds the live records; `claude` runs in `cwd`.
    """
    reached = await _reach(request, events, argv, env, root=root, cwd=cwd)
    if isinstance(reached, str):
        return HarnessResult(end="error", final_message=reached)
    collector = Collector(
        fresh=False
    )  # a live `claude`'s totals run over every turn it took, a resume's over earlier ones
    forget_stop = on_stop(reached.close)  # leaving before the `result` ends the relay and its `claude`
    try:
        code, stderr = await _read_turn(reached, collector, events)
    finally:
        forget_stop()
        reached.close()
    result = collector.build(code, stderr)
    if collector.results and isinstance(api := collector.results[-1].get("duration_api_ms"), int | float):
        # a running total in a live process: the turn's own is what it added
        result = result.model_copy(update={"model_ms": api - reached.api_ms if api >= reached.api_ms else float(api)})
    done = protocol_result(result, sessions.files_of(config, cwd, result.session_id))
    return done.model_copy(update={"live_reused": reached.reused, "live_prepared": reached.prepared})
