"""
The step reporter's calls to the factory API and the artifact store (`StepReporter` in `fact.worker.reporting` extends it).

Every call is best effort: it never raises, and a failure is logged. The worker's client retries while the API
restarts (`fact.core.http_retry`, `api_http`); on top of that each call is retried once, and a streamed upload the
transport cannot send again is retried here on 502/503/504 for as long. Artifacts go straight to the store through
presigned URLs the API issues (`fact.worker.presigned`), every file scrubbed whole unless it already is, then a text
compressed (`fact.core.text_artifacts`); a download gives it back decompressed.
"""

import asyncio
import tempfile
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

import httpx
from fact.core.artifacts import InvalidArtifactKeyError, scrubbed, validate_key
from fact.core.enums import StepExecutor, StepStatus
from fact.core.http_retry import RETRY_STATUSES
from fact.core.logging import get_logger
from fact.core.secrets import SecretsError
from fact.core.served_models import ServedModel
from fact.core.text_artifacts import compress_file, is_text, stored_text
from fact.core.types import StepResult, Usage
from fact.worker import presigned

if TYPE_CHECKING:
    from fact.worker.reporting import StepReporter

log = get_logger(__name__)

SERVER_ERROR = 500
RETRIES = 1  # one retry after the first failed call
RUNTIME_MAX_CHARS = 100  # `steps.harness_version` and `steps.served_model`


def _now() -> datetime:
    return datetime.now(UTC)


def _usage_fields(usage: Usage) -> dict[str, Any]:
    """Return the step's usage as its harness or its script reported it; an unknown cost is sent as an explicit null, never 0."""
    return {
        "tokens_in": usage.tokens_in,
        "tokens_out": usage.tokens_out,
        "cache_read_tokens": usage.cache_read_tokens,
        "cache_write_tokens": usage.cache_write_tokens,
        "cost_usd": None if usage.cost_usd is None else str(usage.cost_usd),
        "usage_partial": usage.partial,
        "turns": usage.turns,
        "peak_context_tokens": usage.peak_context_tokens,
    }


@dataclass
class StepRuntime:
    """
    What ran behind an agent step's harness and model, as the harness reported it; sent with the step's outcome.

    A script step's holds the main model it says it called alone.
    """

    harness_version: str | None = None
    served_model: str | None = None  # the main model that answered
    served_models: list[ServedModel] = field(default_factory=list)  # each one, the main first

    def line(self, harness: str) -> str:
        """Return the log's line saying what ran, each model with its calls when several answered; "" when unknown."""
        if not self.harness_version and not self.served_model:
            return ""
        models = self.served_model or "(model unknown)"
        if len(self.served_models) > 1:
            models = ", ".join(f"{each.model} ({each.calls} calls)" for each in self.served_models)
        return f"ran {harness} {self.harness_version or '(version unknown)'} on {models}"

    def fields(self) -> dict[str, Any]:
        """Return the step's fields that are known; a name too long for its column is left out."""
        body: dict[str, Any] = {}
        for name, value in (("harness_version", self.harness_version), ("served_model", self.served_model)):
            if value is None:
                continue
            if len(value) > RUNTIME_MAX_CHARS:  # no version or model name: it would refuse the whole update
                log.warning("report_skipped", what=f"step {name}", error=f"over {RUNTIME_MAX_CHARS} characters")
                continue
            body[name] = value
        if self.served_models:
            body["served_models"] = [each.model_dump(mode="json") for each in self.served_models]
        return body


class StepApi:
    """The API and store calls of `StepReporter`, which sets `_base`, `_http`, `_policy`, `_sleep`, `_log_dir`, `held` and `_machine_id`."""

    _machine_id: str | None = (
        None  # the runner's machine, recorded on each step it runs; None: on none (a control activity's)
    )

    async def _create_step(  # noqa: PLR0913, PLR0917
        self: StepReporter,
        run_id: str,
        stage_id: str,
        executor: StepExecutor,
        attempt: int,
        harness: str | None,
        model: str | None,
        started: datetime,
        *,
        name: str | None = None,
        provider: str | None = None,
    ) -> str | None:
        body = {
            "stage_id": stage_id,
            "name": name,
            "executor": executor,
            "attempt": attempt,
            "queued_at": started.isoformat(),
            "started_at": started.isoformat(),
            "harness": harness,
            "model": model,
            "provider": provider,
            "machine_id": self._machine_id,
        }
        response = await self._send("create step", "POST", f"/runs/{run_id}/steps", json=body)
        try:
            return response.json()["id"] if response is not None else None
        except ValueError, KeyError, TypeError:
            log.warning("report_failed", what="create step", error="unexpected response body")
            return None

    async def _patch_step(  # noqa: PLR0913 - the runtime is keyword-only
        self: StepReporter,
        step_id: str,
        result: StepResult,
        log_ref: str | None,
        transcript_ref: str | None,
        started: datetime,
        *,
        runtime: StepRuntime,
    ) -> None:
        body: dict[str, Any] = {
            "status": StepStatus.FINISHED,
            "outcome": result.outcome,
            "started_at": started.isoformat(),
            "ended_at": _now().isoformat(),
            **_usage_fields(result.usage),
            "outputs": result.outputs,
            **runtime.fields(),
        }
        if log_ref is not None:
            body["log_ref"] = log_ref
        if transcript_ref is not None:
            body["transcript_ref"] = transcript_ref
        await self._send("update step", "PATCH", f"/steps/{step_id}", json=body)

    async def send_inputs(
        self: StepReporter, step_id: str, inputs: dict[str, Any], instructions: list[dict[str, Any]] | None = None
    ) -> None:
        body: dict[str, Any] = {"inputs": inputs}
        if instructions:
            body["instructions"] = instructions
        await self._send("record step inputs", "PATCH", f"/steps/{step_id}", json=body)

    async def send_commands(
        self: StepReporter, run_id: str, repository: str, harness: str, commands: list[dict[str, Any]]
    ) -> None:
        """Keep the commands a session reported for the repository it ran in, replacing the last ones (the menu's)."""
        body = {"repository": repository, "harness": harness, "commands": commands}
        await self._send("report commands", "PUT", f"/runs/{run_id}/reported-commands", json=body)

    async def handoff_note(self: StepReporter, run_id: str) -> str | None:
        """Read the handoff note run `run_id` left; None if it left none, or (after one retry) if refused or unreachable."""
        response = await self._send("read handoff note", "GET", f"/runs/{run_id}/handoff-note")
        try:
            return response.json()["note"] if response is not None else None
        except ValueError, KeyError, TypeError:
            log.warning("report_failed", what="read handoff note", error="unexpected response body")
            return None

    async def download(self: StepReporter, key: str) -> bytes | None:
        """Read an artifact through a presigned URL; None (after one retry) if refused or unreachable."""
        if (url := await self._presign("download artifact", key, "GET")) is None:
            return None
        response = await self._send("download artifact", "GET", url, storage=lambda: ())
        return await asyncio.to_thread(stored_text, key, response.content) if response is not None else None

    async def local_artifact(self: StepReporter, key: str) -> bytes | None:
        """
        Read a step's artifact from this machine's step logs, where its step wrote it, scrubbed as its upload is.

        None when the file is not here or cannot be read or scanned: what is on disk is raw, never to be used as is.
        """
        try:
            return await asyncio.to_thread(self._local_scrubbed, key)
        except (OSError, SecretsError) as exc:
            log.warning("report_failed", what="read local artifact", error=str(exc) or type(exc).__name__)
            return None

    def _local_scrubbed(self: StepReporter, key: str) -> bytes | None:
        try:
            top, *parts = validate_key(key).split("/")
        except InvalidArtifactKeyError:
            return None
        root = self._log_dir.resolve()
        path = root.joinpath(*parts).resolve()
        if top != "runs" or not path.is_relative_to(root) or not path.is_file():
            return None
        return self._scrubbed(path)

    async def upload(self: StepReporter, key: str, path: Path, *, scrubbed: bool = False) -> bool:
        """
        Upload a file through a presigned URL, scrubbed whole unless it already is, a text compressed; False if it was not.

        This is a file's final upload (the live ones are `LiveOutput`'s). Not uploaded: the scan failed, or the store refused or was out of reach (after one retry). It stays on disk.
        """
        with tempfile.TemporaryDirectory(prefix="fact-upload-", ignore_cleanup_errors=True) as folder:
            try:
                ready = await asyncio.to_thread(self._ready, key, path, Path(folder), scrubbed=scrubbed)
            except (OSError, SecretsError) as exc:
                log.warning("report_failed", what="prepare artifact", error=str(exc) or type(exc).__name__)
                return False
            return await self._upload_file(key, ready)

    def _ready(self: StepReporter, key: str, path: Path, folder: Path, *, scrubbed: bool) -> Path:
        """Return the file to store for `path`: scrubbed unless it already is, then compressed when it is a text."""
        if not scrubbed:
            clean = folder / "scrubbed"
            clean.write_bytes(self._scrubbed(path))
            path = clean
        if not is_text(key):
            return path
        compress_file(path, folder / "compressed")
        return folder / "compressed"

    def _scrubbed(self: StepReporter, path: Path) -> bytes:
        return scrubbed(path.read_bytes(), self.held())

    async def _upload_file(self: StepReporter, key: str, path: Path) -> bool:
        if (url := await self._presign("upload artifact", key, "PUT")) is None:
            return False
        size = (await asyncio.to_thread(path.stat)).st_size
        response = await self._send("upload artifact", "PUT", url, storage=lambda: (path, size))
        return response is not None

    async def _presign(self: StepReporter, what: str, key: str, method: Literal["GET", "PUT"]) -> str | None:
        response = await self._send(what, "POST", presigned.URLS_PATH, json=presigned.presign_body(key, method))
        try:
            return str(response.json()["url"]) if response is not None else None
        except ValueError, KeyError, TypeError:
            log.warning("report_failed", what=what, error="unexpected response body")
            return None

    async def _send(
        self: StepReporter,
        what: str,
        method: str,
        path: str,
        storage: Callable[[], tuple[()] | tuple[Path, int]] | None = None,
        **kwargs: Any,  # noqa: ANN401
    ) -> httpx.Response | None:
        """
        One API call with one retry (more while the API restarts). Never raises: returns None and logs a warning.

        With `storage`, `path` is a presigned URL, sent without the API client's headers: `storage()` gives the file
        and size to upload, or nothing for a download, each attempt anew (a fresh upload stream each time).
        """
        deadline, delay, retries = time.monotonic() + self._policy.budget_s, self._policy.first_delay_s, 0
        while True:
            try:
                if storage is not None:
                    request = presigned.storage_request(self._http, method, path, *storage())
                    response = await self._http.send(request, auth=None)  # the URL is its own credential
                else:
                    request = self._http.build_request(method, self._base + path, **kwargs)
                    response = await self._http.send(request)
                response.raise_for_status()
            except (httpx.HTTPError, OSError) as exc:
                log.warning("report_failed", what=what, attempt=retries + 1, error=str(exc) or type(exc).__name__)
                status = exc.response.status_code if isinstance(exc, httpx.HTTPStatusError) else None
                if status in RETRY_STATUSES and time.monotonic() < deadline:  # the API restarting
                    await self._sleep(delay)
                    delay = self._policy.next_delay(delay)
                    continue
                if (status is not None and status < SERVER_ERROR) or retries >= RETRIES:
                    return None  # a 4xx will not succeed on retry
                retries += 1
            else:
                return response
