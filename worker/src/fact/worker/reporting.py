"""
Step reporter: the one way an activity reports a step to the factory API.

`StepReporter.step(...)` creates the step row, binds `run_id` and `step_id` to logs, keeps the step's output in a local
log file, sends that file and the agent transcript next to it as they grow (`fact.worker.live_output`), and on exit
uploads that file, patches the step with its outcome and usage, and returns a `StepResult`. Nothing leaves unscrubbed
(`19-cloud.md`, Secrets are scrubbed on write): the log and transcripts go as their scrubbed copies
(`fact.worker.scrubbed_output`, whole lines), and every other artifact is scrubbed whole before its upload
(`fact.core.artifacts.scrubbed`), each with the secrets the runner holds then (`held`); a scan that fails uploads
nothing. What the GitHub client scrubbed from the step's posts (`fact.core.github.scrubbed_posts`), and what betterleaks
found in what it pushed (`StepContext.pushed_secrets`), becomes a warning on its outputs and one `secret_scrubbed`
notification (`fact.worker.scrubbed_posts`). Artifacts go straight to the store through presigned URLs the API issues
(`fact.worker.presigned`): the runner holds no storage credential. Steps never depend on the API being up: every API
call is best effort, failures are logged, and the log file stays on disk. The worker's client retries while the API
restarts (`fact.core.http_retry`, `api_http`); on top of that each call is retried once, and a streamed upload the
transport cannot send again is retried here on 502/503/504 for as long.
"""

import asyncio
import tempfile
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

import httpx
from fact.core.artifacts import scrubbed, step_key
from fact.core.enums import StepExecutor, StepOutcome, StepStatus
from fact.core.github import ScrubbedField, scrubbed_posts
from fact.core.http_retry import RETRY_STATUSES, WORKER_POLICY, RetryPolicy
from fact.core.logging import bind_run, get_logger
from fact.core.payload_text import limit_text
from fact.core.secrets import Held, SecretsError, scrub_held
from fact.core.types import SUMMARY_MAX_BYTES, StepResult, Usage
from fact.worker import presigned
from fact.worker.cancellation import cancellation
from fact.worker.live_output import LIVE_INTERVAL, LiveOutput
from fact.worker.push_check import PushFinding
from fact.worker.scrubbed_output import ScrubbedCopy
from fact.worker.scrubbed_posts import push_warning, pushed_notification, scrub_warning, scrubbed_notification

log = get_logger(__name__)

API_PREFIX = "/api/v1"
LOG_NAME = "output.log"
TRANSCRIPT_NAME = "transcript.jsonl"  # the agent's raw output, as its harness printed it
EVENTS_NAME = "events.jsonl"  # fact's transcript events of an agent step (`fact.core.harness_protocol`)
SERVER_ERROR = 500
RETRIES = 1  # one retry after the first failed call
DEFAULT_LOG_DIR = Path(tempfile.gettempdir()) / "fact-steps"
OUTPUT_NAMES = (LOG_NAME, TRANSCRIPT_NAME, EVENTS_NAME)  # a step's live outputs, uploaded as scrubbed copies


def _now() -> datetime:
    return datetime.now(UTC)


class StepContext:
    """What a step body sees: log lines, artifacts and the final result."""

    def __init__(self, reporter: StepReporter, run_id: str, stage_id: str, attempt: int, log_path: Path) -> None:
        self._reporter = reporter
        self.run_id = run_id
        self.stage_id = stage_id
        self.attempt = attempt
        self.step_id: str | None = None  # None when the API could not create the step
        self.log_path = log_path
        # the scrubbed copies of the log and transcripts, by file name: what is uploaded of them
        self.outputs = {n: ScrubbedCopy(log_path.with_name(n), reporter.held) for n in OUTPUT_NAMES}
        for copy in self.outputs.values():
            copy.reset()  # a fresh attempt never appends to an old file
        self._log_file = log_path.open("a", encoding="utf-8", newline="\n", buffering=1)
        self.result: StepResult | None = None  # set by `finish`; final (with `log_ref`) after the block ends
        self.transcript_ref: str | None = None  # set by `attach_transcript`; kept even if the body raises
        # the usage reported so far (a whole session's, or a cut-short session's messages), recorded if the body
        # raises or never calls `finish`
        self.reported_usage: Usage | None = None
        self.live: asyncio.Task[None] | None = None  # sends the log and transcript while the step runs
        self.live_output: LiveOutput | None = None  # what `live` runs; a final upload retires its key from it
        self.scrubbed: list[ScrubbedField] = []  # what the GitHub client scrubbed from the step's posts
        self.pushed_secrets: list[PushFinding] = []  # betterleaks' findings in what the step pushed (`git_push`)
        # scrubs the secrets the step's command was given out of its log and result (`fact.worker.secrets`)
        self.held: Held = {}

    def scrub(self, text: str) -> str:
        return scrub_held(text, self.held)

    def held_now(self) -> Held:
        """Return every exact secret scrubbed from the step's outputs: the runner's now, and its command's."""
        return {**self._reporter.held(), **self.held}

    def scrub_data(self, value: Any) -> Any:  # noqa: ANN401 - any JSON value
        """Return JSON data with every string in it scrubbed."""
        if isinstance(value, str):
            return self.scrub(value)
        if isinstance(value, dict):
            return {k: self.scrub_data(v) for k, v in value.items()}
        if isinstance(value, list):
            return [self.scrub_data(v) for v in value]
        return value

    def log(self, line: str) -> None:
        """Append a line to the step's local `output.log`, scrubbed of the secrets its command was given."""
        self._log_file.write(self.scrub(line.rstrip("\n")) + "\n")

    async def attach(self, name: str, path: Path) -> str:
        """Upload `path` as an artifact of this step and return its key (deterministic, even if the upload failed)."""
        key = step_key(self.run_id, self.stage_id, self.attempt, name)
        await self.upload(key, path)
        return key

    async def upload(self, key: str, path: Path) -> bool:
        """Upload one of the step's outputs as its scrubbed copy, every line; any other file scrubbed whole."""
        if self.live_output is not None:  # this upload is the key's final one: no live upload may land after it
            await self.live_output.retire(key)
        copy = self.outputs.get(path.name)
        if copy is None or copy.raw != path:
            return await self._reporter.upload(key, path)
        try:
            await asyncio.to_thread(copy.catch_up, final=True)
        except SecretsError as exc:
            log.warning("report_failed", what="scrub step output", error=str(exc))
            return False
        return await self._reporter.upload(key, copy.path, scrubbed=True)

    async def record_inputs(self, inputs: dict[str, Any], instructions: list[dict[str, Any]] | None = None) -> None:
        """Record what this attempt received on its row (`steps.inputs`, `steps.instructions`), now; best effort."""
        if self.step_id is not None:
            await self._reporter.send_inputs(self.step_id, inputs, instructions)

    async def attach_transcript(self, path: Path) -> str | None:
        """Upload the agent transcript and record it as the step's `transcript_ref`; None if the upload failed."""
        key = step_key(self.run_id, self.stage_id, self.attempt, TRANSCRIPT_NAME)
        if self.step_id is not None and await self.upload(key, path):
            self.transcript_ref = key
        return self.transcript_ref

    def finish(
        self,
        outcome: StepOutcome,
        summary: str = "",
        outputs: dict[str, Any] | None = None,
        usage: Usage | None = None,
    ) -> None:
        """Record the step's outcome, scrubbed of the secrets its command was given; sent when the block ends."""
        self.result = StepResult(
            outcome=outcome,
            summary=limit_text(self.scrub(summary), SUMMARY_MAX_BYTES),
            outputs=self.scrub_data(outputs or {}),
            usage=usage or Usage(),
        )

    def warn(self, warning: str) -> None:
        """Log `warning` and add it to the outputs of the result the step finished with (`outputs.warning`)."""
        self.log(warning)
        if self.result is not None:
            earlier = self.result.outputs.get("warning")
            outputs = {**self.result.outputs, "warning": f"{earlier}\n{warning}" if earlier else warning}
            self.result = self.result.model_copy(update={"outputs": outputs})

    def close_log(self) -> None:
        self._log_file.close()


def _usage_fields(usage: Usage) -> dict[str, Any]:
    """Return the step's usage as reported; a cost nobody reported is sent as an explicit null, never 0."""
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


class StepReporter:
    def __init__(  # noqa: PLR0913
        self,
        api_base_url: str,
        http_client: httpx.AsyncClient,
        log_dir: Path | None = None,
        *,
        policy: RetryPolicy = WORKER_POLICY,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        live_interval: float = LIVE_INTERVAL,
        held: Callable[[], Held] = dict,
    ) -> None:
        """`held` gives the secrets the runner holds now (its settings', its runs' tokens), scrubbed from uploads."""
        self._base = api_base_url.rstrip("/") + API_PREFIX
        self._http = http_client
        self._log_dir = log_dir or DEFAULT_LOG_DIR
        self._policy, self._sleep, self._live_interval = policy, sleep, live_interval
        self.held = held

    @asynccontextmanager
    async def step(  # noqa: PLR0913, PLR0917
        self,
        run_id: str,
        stage_id: str,
        executor: StepExecutor,
        attempt: int,
        harness: str | None = None,
        model: str | None = None,
        *,
        name: str | None = None,
        started_at: datetime | None = None,
        inputs: dict[str, Any] | None = None,
    ) -> AsyncIterator[StepContext]:
        """
        Report one step attempt; `started_at` when it started before this activity (a wait over several polls).

        `inputs`, known before the body runs, are recorded at once (`StepContext.record_inputs` for those found later).

        Raising in the body gives `failed_error` and re-raises; a body that never calls
        `finish` also ends as `failed_error`, since silence is not a pass.
        """
        step_key(run_id, stage_id, attempt, LOG_NAME)  # refuses unsafe ids before anything touches the disk
        log_path = self._log_dir / run_id / stage_id / str(attempt) / LOG_NAME
        log_path.parent.mkdir(parents=True, exist_ok=True)
        ctx = StepContext(self, run_id, stage_id, attempt, log_path)
        started = started_at or _now()
        log.info("step_started", run_id=run_id, stage_id=stage_id, executor=executor, attempt=attempt)
        ctx.step_id = await self._create_step(run_id, stage_id, executor, attempt, harness, model, started, name=name)
        if inputs is not None:
            await ctx.record_inputs(inputs)
        if ctx.step_id is not None:
            ctx.live_output = self._live(ctx)
            ctx.live = asyncio.create_task(ctx.live_output.run())
        try:
            with bind_run(run_id, ctx.step_id), scrubbed_posts() as ctx.scrubbed:
                try:
                    yield ctx
                except asyncio.CancelledError as exc:
                    cancelled = cancellation(exc)
                    ctx.log(f"step {cancelled.message}")
                    ctx.log(cancelled.detail)
                    log.warning("step_cancelled", outcome=cancelled.outcome, detail=cancelled.detail)
                    ctx.finish(cancelled.outcome, cancelled.message, usage=ctx.reported_usage)
                    raise
                except BaseException as exc:
                    error = limit_text(f"{type(exc).__name__}: {exc}", SUMMARY_MAX_BYTES)
                    ctx.log(f"step failed: {error}")
                    ctx.finish(StepOutcome.FAILED_ERROR, error, usage=ctx.reported_usage)
                    raise
                finally:
                    await self._finalize(ctx, started)
        finally:
            ctx.close_log()

    async def open_step(
        self, run_id: str, stage_id: str, executor: StepExecutor, attempt: int, started_at: datetime
    ) -> None:
        """Show a step running before the activity that ends it (a wait's first poll); `step(...)` takes it over."""
        await self._create_step(run_id, stage_id, executor, attempt, None, None, started_at)

    def _live(self, ctx: StepContext) -> LiveOutput:
        files = {step_key(ctx.run_id, ctx.stage_id, ctx.attempt, n): copy for n, copy in ctx.outputs.items()}
        return LiveOutput(self._http, self._base, files, self._live_interval)

    async def _finalize(self, ctx: StepContext, started: datetime) -> None:
        if ctx.live is not None:  # stopped before the final upload, which replaces what it sent
            ctx.live.cancel()
            await asyncio.wait([ctx.live])
        if ctx.result is None:
            ctx.log("step ended without reporting an outcome")
            ctx.finish(StepOutcome.FAILED_ERROR, "Step ended without reporting an outcome", usage=ctx.reported_usage)
        if ctx.scrubbed:
            ctx.warn(scrub_warning(ctx.scrubbed))
        if ctx.pushed_secrets:
            ctx.warn(push_warning(ctx.pushed_secrets))
        if ctx.scrubbed or ctx.pushed_secrets:
            await self._notify_scrubbed(ctx)
        result = ctx.result
        ctx.close_log()
        log_ref = None
        if ctx.step_id is not None:
            key = step_key(ctx.run_id, ctx.stage_id, ctx.attempt, LOG_NAME)
            log_ref = key if await ctx.upload(key, ctx.log_path) else None
            await self._patch_step(ctx.step_id, result, log_ref, ctx.transcript_ref, started)
        ctx.result = result.model_copy(update={"log_ref": log_ref, "transcript_ref": ctx.transcript_ref})
        log.info("step_finished", outcome=result.outcome, log_ref=log_ref, stage_id=ctx.stage_id)

    async def _notify_scrubbed(self, ctx: StepContext) -> None:
        """Send the run's one `secret_scrubbed` for this step; keyed by its row, else by its stage and attempt."""
        step = ctx.step_id or f"{ctx.stage_id}-{ctx.attempt}"
        if ctx.scrubbed:
            notification = scrubbed_notification(ctx.run_id, step, ctx.scrubbed)
        else:  # the same key: one per step, whatever found it
            notification = pushed_notification(ctx.run_id, step, ctx.pushed_secrets)
        await self._send("notify secret_scrubbed", "POST", "/notifications", json=notification.model_dump(mode="json"))

    async def _create_step(  # noqa: PLR0913, PLR0917
        self,
        run_id: str,
        stage_id: str,
        executor: StepExecutor,
        attempt: int,
        harness: str | None,
        model: str | None,
        started: datetime,
        *,
        name: str | None = None,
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
        }
        response = await self._send("create step", "POST", f"/runs/{run_id}/steps", json=body)
        try:
            return response.json()["id"] if response is not None else None
        except ValueError, KeyError, TypeError:
            log.warning("report_failed", what="create step", error="unexpected response body")
            return None

    async def _patch_step(
        self,
        step_id: str,
        result: StepResult,
        log_ref: str | None,
        transcript_ref: str | None,
        started: datetime,
    ) -> None:
        body: dict[str, Any] = {
            "status": StepStatus.FINISHED,
            "outcome": result.outcome,
            "started_at": started.isoformat(),
            "ended_at": _now().isoformat(),
            **_usage_fields(result.usage),
            "outputs": result.outputs,
        }
        if log_ref is not None:
            body["log_ref"] = log_ref
        if transcript_ref is not None:
            body["transcript_ref"] = transcript_ref
        await self._send("update step", "PATCH", f"/steps/{step_id}", json=body)

    async def send_inputs(
        self, step_id: str, inputs: dict[str, Any], instructions: list[dict[str, Any]] | None = None
    ) -> None:
        body: dict[str, Any] = {"inputs": inputs}
        if instructions:
            body["instructions"] = instructions
        await self._send("record step inputs", "PATCH", f"/steps/{step_id}", json=body)

    async def download_text(self, key: str) -> str | None:
        """Read a UTF-8 artifact through a presigned URL; None (after one retry) if refused or unreachable."""
        data = await self.download(key)
        return data.decode("utf-8", errors="replace") if data is not None else None

    async def download(self, key: str) -> bytes | None:
        """Read an artifact through a presigned URL; None (after one retry) if refused or unreachable."""
        if (url := await self._presign("download artifact", key, "GET")) is None:
            return None
        response = await self._send("download artifact", "GET", url, storage=lambda: ())
        return response.content if response is not None else None

    async def upload(self, key: str, path: Path, *, scrubbed: bool = False) -> bool:
        """
        Upload a file through a presigned URL, scrubbed whole unless it already is; False when it was not.

        Not uploaded: the scan failed, or the store refused or was out of reach (after one retry). It stays on disk.
        """
        if scrubbed:
            return await self._upload_file(key, path)
        try:
            data = await asyncio.to_thread(self._scrubbed, path)
        except (OSError, SecretsError) as exc:
            log.warning("report_failed", what="scrub artifact", error=str(exc) or type(exc).__name__)
            return False
        with tempfile.TemporaryDirectory(prefix="fact-upload-") as folder:
            clean = Path(folder) / path.name
            await asyncio.to_thread(clean.write_bytes, data)
            return await self._upload_file(key, clean)

    def _scrubbed(self, path: Path) -> bytes:
        return scrubbed(path.read_bytes(), self.held())

    async def _upload_file(self, key: str, path: Path) -> bool:
        if (url := await self._presign("upload artifact", key, "PUT")) is None:
            return False
        size = (await asyncio.to_thread(path.stat)).st_size
        response = await self._send("upload artifact", "PUT", url, storage=lambda: (path, size))
        return response is not None

    async def _presign(self, what: str, key: str, method: Literal["GET", "PUT"]) -> str | None:
        response = await self._send(what, "POST", presigned.URLS_PATH, json=presigned.presign_body(key, method))
        try:
            return str(response.json()["url"]) if response is not None else None
        except ValueError, KeyError, TypeError:
            log.warning("report_failed", what=what, error="unexpected response body")
            return None

    async def _send(
        self,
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
