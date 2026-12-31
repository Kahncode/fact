"""
`write_failure_logs`: the whole logs of what failed, written into the run's workspace for the fix session.

A failed check's step stores its log whole (`StepResult.log_ref`), and `wait_for_ci` each failed GitHub Actions job's
(`failures[].log_ref`); the fix session gets only an excerpt and cannot open the artifact store. Before the fix, the
workflow has this activity write each log at `<root>/.fact-logs/<stage>-<attempt>-<name>` (`FAILURE_LOGS_DIR`), beside
the clones and outside every repository, so no clone's `git status` lists it and nothing commits it, and names the
paths in the session's context (`fact.sdk.failures`). Each log is read from this machine's step logs when its step
wrote it there, scrubbed as its upload was, so nothing is downloaded back; else from the store
(`StepApi.local_artifact`).
It returns the path of each log written, by artifact key; a log neither gives is left out (the excerpt still says what
failed), and a write the runner refuses is retried.
"""

import re
from pathlib import PurePosixPath

from fact.core.activity_contract import WRITE_FAILURE_LOGS
from fact.core.logging import bind_run, get_logger
from fact.core.step_inputs import FailureLogsInput
from fact.worker.harness_files import write_bytes
from fact.worker.reporting import StepReporter
from fact.worker.runners import Runner, RunnerError
from fact.worker.step_protocol import root_path
from temporalio import activity
from temporalio.exceptions import ApplicationError

FAILURE_LOGS_DIR = ".fact-logs"
_UNSAFE = re.compile(r"[^\w.-]")

log = get_logger(__name__)


def log_name(key: str) -> str:
    """
    Return the file name of a log in `FAILURE_LOGS_DIR`, safe as a path part: `test-2-output.log`.

    It is all of its key (`fact.core.artifacts.step_key`) after the run: every check's log is named `output.log`, and
    only the stage and the attempt tell two apart, a check's runs in several repositories being an attempt each.
    """
    return _UNSAFE.sub("_", "-".join(PurePosixPath(key).parts[2:]))


class FailureLogActivities:
    def __init__(self, runner: Runner, reporter: StepReporter) -> None:
        self._runner = runner
        self._reporter = reporter

    @activity.defn(name=WRITE_FAILURE_LOGS)
    async def write_failure_logs(self, spec: FailureLogsInput) -> dict[str, str]:
        """Write each log of `spec.logs` in the workspace; return its path, in the runner's terms, by artifact key."""
        written: dict[str, str] = {}
        with bind_run(spec.run_id):
            for key in spec.logs:
                data = await self._reporter.local_artifact(key)
                if data is None:
                    data = await self._reporter.download(key)
                if data is None:
                    log.warning("failure_log_unavailable", key=key)
                    continue
                path = root_path(self._runner, spec.handle, FAILURE_LOGS_DIR, log_name(key))
                try:
                    await write_bytes(self._runner, spec.handle, path, data)
                except RunnerError as exc:
                    msg = f"writing the log {key} failed: {exc}"
                    raise ApplicationError(msg) from exc  # retried: the runner may be busy
                written[key] = path
        return written
