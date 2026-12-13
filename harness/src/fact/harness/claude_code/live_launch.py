"""
The live session's relay process (`fact.harness.claude_code.live_relay`): `launch` starts it detached, `serve` runs it.

The harness runs `python -m fact.harness.claude_code.live_launch launch`, which starts `serve` in its own session (or
process group on Windows) so the runner's kill of the harness does not reach it, and exits.
"""

import asyncio
import contextlib
import json
import subprocess
import sys
from typing import Any

from fact.harness.claude_code.live_relay import Relay

MODULE = "fact.harness.claude_code.live_launch"


def _launch() -> int:
    """Start the relay detached (its own session, or process group on Windows) and exit, its stdout passed on."""
    config = sys.stdin.buffer.read()
    if sys.platform == "win32":
        detach: dict[str, Any] = {
            "creationflags": subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.DETACHED_PROCESS,
        }
    else:
        detach = {"start_new_session": True}
    relay = subprocess.Popen(  # noqa: S603 - this interpreter, this module
        [sys.executable, "-P", "-m", MODULE, "serve"],
        stdin=subprocess.PIPE,
        stdout=sys.stdout.fileno(),
        stderr=subprocess.DEVNULL,
        **detach,
    )
    assert relay.stdin is not None  # noqa: S101
    with relay.stdin:
        relay.stdin.write(config)
    relay.returncode = 0  # it lives on, detached: nothing here waits for it
    return 0


def _serve() -> int:
    config = json.loads(sys.stdin.buffer.read())
    relay = Relay(config)
    try:
        asyncio.run(relay.run())
    except OSError as exc:  # `claude` or the socket could not start: said on the ready line, if not yet printed
        with contextlib.suppress(OSError, ValueError):
            sys.stdout.write(json.dumps({"error": f"cannot start the live session: {exc}"}) + "\n")
            sys.stdout.flush()
        return 1
    return 0


def main(argv: list[str] | None = None) -> int:
    mode = (argv if argv is not None else sys.argv[1:])[:1]
    if mode == ["launch"]:
        return _launch()
    if mode == ["serve"]:
        return _serve()
    sys.stderr.write(f"usage: python -m {MODULE} launch|serve\n")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
