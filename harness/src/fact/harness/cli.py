"""
`fact-harness <name>`: run one agent session by the harness protocol (`fact.core.harness_protocol`).

The runner starts it in the run's sandbox, in the workspace root, with the protocol's variables set. It exits 0
whenever it wrote a result, whatever the session's end; another exit code means it could not run at all. The runner's
signal to stop ends the agent, not the harness, which then writes the result (`fact.harness.stopping`).
"""

import argparse
import asyncio
import sys
from collections.abc import Awaitable, Callable

from fact.core.harness_protocol import HarnessRequest, HarnessResult
from fact.harness.claude_code.adapter import run_claude_code
from fact.harness.codex.adapter import run_codex
from fact.harness.pi.adapter import run_pi
from fact.harness.protocol_io import Events, ProtocolError, read_request, write_result
from fact.harness.stopping import listening, stopped_result

type Harness = Callable[[HarnessRequest, Events], Awaitable[HarnessResult]]
HARNESSES: dict[str, Harness] = {"claude-code": run_claude_code, "codex": run_codex, "pi": run_pi}


async def _run(name: str) -> int:
    request = read_request()
    events = Events.open()
    try:
        with listening():
            result = stopped_result(await HARNESSES[name](request, events))
    finally:
        events.close()
    write_result(result)
    return 0


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="fact-harness", description=__doc__.splitlines()[1])
    parser.add_argument("name", choices=sorted(HARNESSES))
    args = parser.parse_args(argv)
    try:
        code = asyncio.run(_run(args.name))
    except ProtocolError as exc:
        sys.stderr.write(f"fact-harness: {exc}\n")
        code = 2
    raise SystemExit(code)


if __name__ == "__main__":
    main()
