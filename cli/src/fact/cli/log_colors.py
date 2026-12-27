"""
Colours for the children's log lines `fact dev` prints.

The children write plain text to their log files, which people and tools read (`fact-diagnose` searches them for
`[error`), and a child outlives the terminal it was started from. So the colours are added to the lines as they are
printed, when `fact dev`'s own stdout is a terminal, and never reach a file.
"""

import os
import re
import sys
from collections.abc import Mapping
from typing import TextIO

RESET, BOLD, DIM = "\x1b[0m", "\x1b[1m", "\x1b[2m"
RED, GREEN, YELLOW, BLUE, CYAN = (f"\x1b[{code}m" for code in (31, 32, 33, 34, 36))
LEVELS = {"debug": BLUE, "info": GREEN, "warning": YELLOW, "error": RED, "critical": RED + BOLD}

# structlog's console line (`fact.core.logging`): `<time> [<level>] <event> [<logger>] <key>=<value> ...`
_LINE = re.compile(r"(?P<time>\d{4}-\d\d-\d\dT\S+) \[(?P<level>[a-z]+)(?P<pad> *)\] (?P<rest>.*)", re.DOTALL)
_LOGGER = re.compile(r"(?P<event>.*?)(?P<gap> +)\[(?P<logger>[\w.]+)\](?P<fields>.*)", re.DOTALL)
_KEY = re.compile(r"(?<= )(\w+)=")

_STDOUT_HANDLE = -11
_VIRTUAL_TERMINAL = 0x0004


def _windows_console_takes_colors() -> bool:
    """Turn on ANSI codes in the console stdout is (an older one has them off); whether it takes them."""
    import ctypes  # noqa: PLC0415 (Windows only)

    kernel32 = ctypes.WinDLL("kernel32")  # ty: ignore[missing-attribute] - Windows only
    kernel32.GetStdHandle.restype = ctypes.c_void_p
    handle, mode = ctypes.c_void_p(kernel32.GetStdHandle(_STDOUT_HANDLE)), ctypes.c_uint32()
    if not kernel32.GetConsoleMode(handle, ctypes.byref(mode)):
        return True  # a terminal that is no Windows console (mintty): it takes them
    return bool(kernel32.SetConsoleMode(handle, mode.value | _VIRTUAL_TERMINAL))


def use_colors(stream: TextIO | None = None, environ: Mapping[str, str] = os.environ) -> bool:
    """Whether to colour what goes to `stream` (stdout): it is a terminal and `NO_COLOR` is unset or empty."""
    if environ.get("NO_COLOR") or not (stream or sys.stdout).isatty():
        return False
    return sys.platform != "win32" or _windows_console_takes_colors()


def colored(line: str) -> str:
    """`line` with its time, level, event, logger and keys coloured; one that is no structlog line as it is."""
    if (found := _LINE.fullmatch(line)) is None:
        return line
    time, level, pad, rest = found.group("time", "level", "pad", "rest")
    if (parts := _LOGGER.fullmatch(rest)) is not None:
        event, gap, logger, fields = parts.group("event", "gap", "logger", "fields")
        rest = f"{BOLD}{event}{RESET}{gap}[{BLUE}{logger}{RESET}]" + _KEY.sub(rf"{CYAN}\1{RESET}=", fields)
    return f"{DIM}{time}{RESET} [{LEVELS.get(level, '')}{level}{RESET}{pad}] {rest}"
