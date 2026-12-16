"""
`save_session` and `restore_session`: an agent session's files to the artifact store and back, over a long wait.

A run in a long wait tears its workspace down; when the wait is inside a session (a question), the workflow saves the
session's files first and restores them in the fresh workspace, so the harness resumes the session with its context
(`fact.sdk.long_waits`). Which files hold a session is what the harness's result named, recorded in the workspace by
the agent step (`fact.worker.harness_files`); they go to the store as one bundle and come back at the same paths. The
bytes go through presigned URLs, as every artifact of a runner does, each file scrubbed whole first
(`fact.core.artifacts.scrubbed`, with the secrets the runner holds; `docs/spec/secrets.md`, Secrets are scrubbed on
write), so a resumed session has the scrubbed text. Both are idempotent: the key is the session's.
"""

import asyncio
import base64
import json
import tempfile
from pathlib import Path

from fact.core.activity_contract import RESTORE_SESSION, SAVE_SESSION
from fact.core.artifacts import scrubbed
from fact.core.logging import bind_run, get_logger
from fact.core.secrets import SecretsError
from fact.core.session_inputs import SessionFileInput
from fact.worker.harness_files import read_bytes, record_session_files, session_files, write_bytes
from fact.worker.reporting import StepReporter
from fact.worker.runners import Runner, RunnerError
from temporalio import activity
from temporalio.exceptions import ApplicationError

log = get_logger(__name__)


def bundle(files: dict[str, bytes]) -> bytes:
    """Return the stored form of a session: each file's sandbox path and bytes."""
    entries = [{"path": path, "data": base64.b64encode(data).decode("ascii")} for path, data in files.items()]
    return json.dumps({"files": entries}).encode("utf-8")


def unbundle(data: bytes) -> dict[str, bytes]:
    """Return the files of a stored session; `ValueError` when it is not one."""
    entries = json.loads(data)["files"]
    return {str(e["path"]): base64.b64decode(e["data"], validate=True) for e in entries}


class SessionActivities:
    def __init__(self, runner: Runner, reporter: StepReporter) -> None:
        self._runner = runner
        self._reporter = reporter

    async def _read(self, spec: SessionFileInput) -> dict[str, bytes]:
        paths = await session_files(self._runner, spec.handle, spec.session_id) or []
        files = {}
        for path in paths:
            if (data := await read_bytes(self._runner, spec.handle, path)) is not None:
                files[path] = await asyncio.to_thread(scrubbed, data, self._reporter.held())
        return files

    @activity.defn(name=SAVE_SESSION)
    async def save_session(self, spec: SessionFileInput) -> bool:
        """Upload the session's files as `spec.key`; False when the workspace holds none (nothing to resume)."""
        with bind_run(spec.run_id):
            try:
                files = await self._read(spec)
            except (RunnerError, SecretsError) as exc:
                msg = f"reading session {spec.session_id} failed: {exc}"
                raise ApplicationError(msg) from exc  # retried: the runner may be busy, the scan may pass
            if not files:
                log.warning("session_file_missing", session_id=spec.session_id)
                return False
            with tempfile.TemporaryDirectory() as folder:
                path = Path(folder) / "session.json"
                path.write_bytes(bundle(files))
                if not await self._reporter.upload(spec.key, path, scrubbed=True):  # each file is
                    msg = f"uploading session {spec.session_id} failed"
                    raise ApplicationError(msg)
            log.info("session_saved", session_id=spec.session_id, key=spec.key, files=len(files))
            return True

    @activity.defn(name=RESTORE_SESSION)
    async def restore_session(self, spec: SessionFileInput) -> None:
        """Write the session's files from `spec.key` back into the workspace, at the paths they were saved from."""
        with bind_run(spec.run_id):
            data = await self._reporter.download(spec.key)
            if data is None:  # missing, or the store out of reach: retried, unless the caller falls back
                msg = f"downloading session {spec.session_id} ({spec.key}) failed"
                raise ApplicationError(msg, non_retryable=spec.fallback)
            try:
                files = unbundle(data)
            except (ValueError, KeyError, TypeError) as exc:
                msg = f"session {spec.session_id} ({spec.key}) is not a saved session: {exc}"
                raise ApplicationError(msg, non_retryable=True) from exc
            try:
                for path, content in files.items():
                    await write_bytes(self._runner, spec.handle, path, content)
                await record_session_files(self._runner, spec.handle, spec.session_id, list(files))
            except RunnerError as exc:
                msg = f"writing session {spec.session_id} failed: {exc}"
                raise ApplicationError(msg) from exc
            log.info("session_restored", session_id=spec.session_id, key=spec.key, files=len(files))
