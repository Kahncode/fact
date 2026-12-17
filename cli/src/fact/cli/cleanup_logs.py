"""
`fact cleanup`'s process logs, in `<data_dir>/run/`: those nothing writes or reads any more.

The logs of a worker generation go with its record. A long-lived process's log (`api.log`) starts a new file once over
`processes.MAX_LOG_BYTES`, the one before kept as `<name>.log.1`: that one goes, and so does a log over the limit whose
process is not running.
"""

import re
from collections.abc import Iterable
from pathlib import Path

from fact.cli.processes import MAX_LOG_BYTES, RunDir
from fact.cli.removal import Report, delete
from fact.core.generations import WORKER_PREFIX, WORKER_ROLES, generations_dir
from fact.core.process_records import live_records
from fact.core.settings import Settings

# the processes `fact dev` starts again under the same name, beside a generation's workers
LONG_LIVED = ("api", "temporal", *(f"{WORKER_PREFIX}{role}" for role in WORKER_ROLES))
_GENERATION_LOG = re.compile(rf"^{WORKER_PREFIX}(\d+-(?:[0-9a-f]{{12}}|unknown))(?:-\w+)?\.log(?:\.1)?$")


def _delete_all(paths: Iterable[Path]) -> str | None:
    errors = [error for path in paths if (error := delete(path)) is not None]
    return "; ".join(errors) or None


def _megabytes(paths: Iterable[Path]) -> str:
    return f"{sum(p.stat().st_size for p in paths) / 2**20:.0f} MB"


def clean_logs(settings: Settings, runs: RunDir, report: Report) -> None:
    """Remove the logs of removed generations and the old output of long-lived processes, after the versions."""
    # listed before the records are read: a generation's record exists before its workers write a log
    logs = sorted(runs.path.glob("*.log*"))
    records = generations_dir(settings.data_dir)
    live = live_records(runs.path)

    def gone(generation_id: str) -> bool:
        forgotten = f"generation record {generation_id}" in report.removed  # dry, it is still there
        return forgotten or not (records / f"{generation_id}.json").exists()

    old = [p for p in logs if (m := _GENERATION_LOG.match(p.name)) and gone(m[1]) and p.name.split(".")[0] not in live]
    if old:
        what = f"{len(old)} worker log(s) ({_megabytes(old)})"
        report.remove(what, "their generations are gone", lambda: _delete_all(old))
    for name in LONG_LIVED:
        for path, why in (
            (runs.old_log_path(name), "the output before its current log"),
            (runs.log_path(name), "it is over the size limit and its process is not running"),
        ):
            current = path == runs.log_path(name)
            if path not in logs or (current and (name in live or path.stat().st_size <= MAX_LOG_BYTES)):
                continue
            report.remove(f"log {path.name} ({_megabytes([path])})", why, lambda p=path: delete(p))
