"""
A step output's scrubbed copy: what the runner uploads of a log or transcript (`secrets.md`, Secrets are scrubbed on write).

The agent and the commands write the raw file; `ScrubbedCopy.catch_up` reads what it gained since the last call and
appends it to the copy (`<name>.scrubbed`, beside it) scrubbed by `fact.core.secrets` with the secrets the runner holds
now: whole lines only, one scan per call (the live upload calls it about once a second), so a token written over two
writes of the same line is scanned whole. A partial line waits for its newline, or for the call with `final` (the step's
end, or the upload of a finished transcript). A scan that fails leaves the copy as it was, to try again next call:
nothing reaches the copy unscanned.
"""

import threading
from collections.abc import Callable
from pathlib import Path

from fact.core.secrets import Held, scrub

SUFFIX = ".scrubbed"


class ScrubbedCopy:
    """The scrubbed copy of the growing file `raw`, at `path`, scrubbed of what `held()` gives at each call."""

    def __init__(self, raw: Path, held: Callable[[], Held]) -> None:
        self.raw, self.path, self._held = raw, raw.with_name(raw.name + SUFFIX), held
        self._read = 0  # bytes of `raw` already in the copy
        self._lock = threading.Lock()  # the live upload and an attach may catch up at once, each in a thread

    def reset(self) -> None:
        """Start over: a fresh attempt's files."""
        with self._lock:
            self.raw.unlink(missing_ok=True)
            self.path.unlink(missing_ok=True)
            self._read = 0

    def replace(self, data: bytes) -> None:
        """Write `raw` again as `data` and start the copy over: the next call scrubs it whole (a compacted file)."""
        with self._lock:
            self.raw.write_bytes(data)
            self.path.unlink(missing_ok=True)
            self._read = 0

    def catch_up(self, *, final: bool = False) -> int:
        """Append what `raw` gained, scrubbed, up to its last newline (all of it when `final`); return the copy's size."""
        with self._lock:
            if not self.path.exists():
                self.path.touch()
            try:
                with self.raw.open("rb") as f:
                    if f.seek(0, 2) < self._read:  # written again from its start: so is the copy
                        self.path.write_bytes(b"")
                        self._read = 0
                    f.seek(self._read)
                    data = f.read()
            except FileNotFoundError:
                data = b""
            cut = len(data) if final else data.rfind(b"\n") + 1
            if cut:
                text = data[:cut].decode("utf-8", errors="replace")
                scrubbed = scrub(text, self._held()).text  # raises `SecretsError`: nothing appended
                with self.path.open("ab") as out:
                    out.write(scrubbed.encode("utf-8", errors="surrogatepass"))
                self._read += cut
            return self.path.stat().st_size
