"""
`write_ci_logs`: the failed CI jobs' whole logs, written into the run's workspace for the CI fix.

`wait_for_ci` stores each failed GitHub Actions job's log whole as an artifact of its step (`failures[].log_ref`) and
hands the fix session only an excerpt; the session cannot open the artifact store. Before the fix, the workflow has
this activity write each log at `<root>/.fact-ci/<name>` (`CI_LOGS_DIR`), beside the clones and outside every
repository, so no clone's `git status` lists it and nothing commits it, and names the paths in the session's context
(`fact.sdk.failures.ci_failure_context`). Each log is read from this machine's step logs when `wait_for_ci` wrote it
there, scrubbed as its upload was, so nothing is downloaded back; else from the store (`StepApi.local_artifact`).
It returns the path of each log written, by artifact key; a log neither gives is left out (the excerpt still says what
failed), and a write the runner refuses is retried.
"""

import re
from pathlib import PurePosixPath

from fact.core.activity_contract import WRITE_CI_LOGS
from fact.core.change_set_inputs import CILogsInput
from fact.core.logging import bind_run, get_logger
from fact.worker.harness_files import write_bytes
from fact.worker.reporting import StepReporter
from fact.worker.runners import Runner, RunnerError
from fact.worker.step_protocol import root_path
from temporalio import activity
from temporalio.exceptions import ApplicationError

CI_LOGS_DIR = ".fact-ci"
_UNSAFE = re.compile(r"[^\w.-]")

log = get_logger(__name__)


def log_name(key: str) -> str:
    """Return the file name of a log in `CI_LOGS_DIR`: its artifact's own (`job-<id>.log`), safe as a path part."""
    return _UNSAFE.sub("_", PurePosixPath(key).name).lstrip(".") or "job.log"


class CILogActivities:
    def __init__(self, runner: Runner, reporter: StepReporter) -> None:
        self._runner = runner
        self._reporter = reporter

    @activity.defn(name=WRITE_CI_LOGS)
    async def write_ci_logs(self, spec: CILogsInput) -> dict[str, str]:
        """Write each log of `spec.logs` in the workspace; return its path, in the runner's terms, by artifact key."""
        written: dict[str, str] = {}
        with bind_run(spec.run_id):
            for key in spec.logs:
                data = await self._reporter.local_artifact(key)
                if data is None:
                    data = await self._reporter.download(key)
                if data is None:
                    log.warning("ci_log_unavailable", key=key)
                    continue
                path = root_path(self._runner, spec.handle, CI_LOGS_DIR, log_name(key))
                try:
                    await write_bytes(self._runner, spec.handle, path, data)
                except RunnerError as exc:
                    msg = f"writing the CI log {key} failed: {exc}"
                    raise ApplicationError(msg) from exc  # retried: the runner may be busy
                written[key] = path
        return written
