"""
`save_session` and `restore_session`: an agent session's file to the artifact store and back, over a long wait.

A run in a long wait tears its workspace down; when the wait is inside a session (a question), the
workflow saves the session's file first and restores it in the fresh workspace, so `--resume` keeps the agent's context
(`fact.sdk.long_waits`). The harness the stage routes to knows where its sessions live; the bytes go through presigned
URLs, as every artifact of a runner does. Both are idempotent: the key is the session's.
"""

import tempfile
from collections.abc import Mapping
from pathlib import Path

from fact.core.activity_contract import RESTORE_SESSION, SAVE_SESSION, SessionFileInput
from fact.core.logging import bind_run, get_logger
from fact.worker.harnesses import Harness
from fact.worker.reporting import StepReporter
from fact.worker.routing import choose
from fact.worker.runners import RunnerError
from temporalio import activity
from temporalio.exceptions import ApplicationError

log = get_logger(__name__)


class SessionActivities:
    def __init__(self, harnesses: Mapping[str, Harness], reporter: StepReporter) -> None:
        self._harnesses = dict(harnesses)
        self._reporter = reporter

    def _harness(self, spec: SessionFileInput) -> Harness:
        name = choose(spec.stage_id, spec.stages, spec.defaults).harness
        if (harness := self._harnesses.get(name)) is None:
            msg = f"unknown harness {name!r}"
            raise ApplicationError(msg, non_retryable=True)
        return harness

    @activity.defn(name=SAVE_SESSION)
    async def save_session(self, spec: SessionFileInput) -> bool:
        """Upload the session's file as `spec.key`; False when the workspace holds none (nothing to resume)."""
        with bind_run(spec.run_id):
            try:
                data = await self._harness(spec).read_session(spec.handle, spec.session_id)
            except (OSError, RunnerError) as exc:
                msg = f"reading session {spec.session_id} failed: {exc}"
                raise ApplicationError(msg) from exc  # retried: the runner may be busy
            if data is None:
                log.warning("session_file_missing", session_id=spec.session_id)
                return False
            with tempfile.TemporaryDirectory() as folder:
                path = Path(folder) / "session.jsonl"
                path.write_bytes(data)
                if not await self._reporter.upload(spec.key, path):
                    msg = f"uploading session {spec.session_id} failed"
                    raise ApplicationError(msg)
            log.info("session_saved", session_id=spec.session_id, key=spec.key, size=len(data))
            return True

    @activity.defn(name=RESTORE_SESSION)
    async def restore_session(self, spec: SessionFileInput) -> None:
        """Write the session's file from `spec.key` back into the workspace, where `--resume` finds it."""
        with bind_run(spec.run_id):
            data = await self._reporter.download(spec.key)
            if data is None:  # missing, or the store out of reach: retried, unless the caller falls back
                msg = f"downloading session {spec.session_id} ({spec.key}) failed"
                raise ApplicationError(msg, non_retryable=spec.fallback)
            try:
                await self._harness(spec).write_session(spec.handle, spec.session_id, data)
            except (OSError, RunnerError) as exc:
                msg = f"writing session {spec.session_id} failed: {exc}"
                raise ApplicationError(msg) from exc
            log.info("session_restored", session_id=spec.session_id, key=spec.key, size=len(data))
