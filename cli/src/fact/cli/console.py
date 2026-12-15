"""Console output of `fact dev`: every line prefixed by the process it comes from, children's read from their logs."""

import sys
import threading
import time
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

from fact.cli.log_colors import colored, use_colors

FACT_LOG_NAME = "fact-dev.log"  # in `<data_dir>/run/`: what `fact dev` itself said, kept after its terminal is gone
POLL_S = 0.2
PUMP_JOIN_S = 2.0

_print_lock = threading.Lock()


def emit(name: str, width: int, line: str) -> None:
    with _print_lock:
        sys.stdout.write(f"{name:<{width}} | {line.rstrip()}\n")
        sys.stdout.flush()


def fact_logger(name: str, width: int, path: Path) -> Callable[[str], None]:
    """Return `fact dev`'s own log: each line to the console, and with its UTC time appended to `path` (best effort)."""

    def log(line: str) -> None:
        emit(name, width, line)
        stamp = datetime.now(UTC).isoformat(timespec="seconds")
        with _print_lock:
            try:
                path.parent.mkdir(parents=True, exist_ok=True)
                with path.open("a", encoding="utf-8", newline="\n") as out:
                    out.write(f"{stamp} {line.rstrip()}\n")
            except OSError:
                pass  # a log that cannot be written must never stop the supervisor

    return log


class LogTail(threading.Thread):
    """
    Print the lines a child appends to its log, from `offset`, until `finish` and the end of the file.

    They are coloured when stdout is a terminal (`fact.cli.log_colors`); the file stays plain.
    """

    def __init__(self, name: str, width: int, path: Path, offset: int) -> None:
        super().__init__(name=f"tail-{name}", daemon=True)
        self._child, self._width, self._path, self._offset = name, width, path, offset
        self._done = threading.Event()
        self._colors = use_colors()

    def _print(self, raw: bytes) -> None:
        line = raw.decode("utf-8", "replace").rstrip()
        emit(self._child, self._width, colored(line) if self._colors else line)

    def run(self) -> None:
        try:
            log = self._path.open("rb")
        except OSError:  # an adopted child whose log was deleted
            return
        with log:
            log.seek(self._offset)
            pending = b""
            while True:
                if chunk := log.read(65536):
                    *lines, pending = (pending + chunk).split(b"\n")
                    for line in lines:
                        self._print(line)
                elif self._done.is_set():
                    break
                else:
                    time.sleep(POLL_S)
            if pending:
                self._print(pending)

    def finish(self) -> None:
        self._done.set()
        self.join(timeout=PUMP_JOIN_S)
