"""
`write_results`: the runs a results chat is about, written in its workspace for its agent to read and search.

The agent has no way to call the API, so before its first turn the workflow has this activity write, beside the clones
and outside every repository (`fact.core.results_files`), an index of the subject's newest runs (`results/runs.md`)
and the end of their agent transcripts (`results/<run id>/<stage>-<attempt>.md`), each wrapped as untrusted data. The
index is written last, so it names only the files there are, and says which transcript could not be read. A retry
writes the same files again.
"""

import asyncio
import re

import httpx
from fact.core.activity_contract import WRITE_RESULTS
from fact.core.api_paths import api_path
from fact.core.logging import bind_run, get_logger
from fact.core.payload_text import untrusted_block
from fact.core.results_files import (
    INDEX_FILE,
    MAX_TRANSCRIPTS,
    RESULTS_DIR,
    ResultsRun,
    ResultsRuns,
    ResultsStep,
    WriteResultsInput,
    WrittenResults,
)
from fact.core.types import WorkspaceHandle
from fact.worker.factory_api import accepted
from fact.worker.harness_files import write_bytes
from fact.worker.runners import Runner, RunnerError
from fact.worker.step_protocol import root_path
from temporalio import activity
from temporalio.exceptions import ApplicationError

log = get_logger(__name__)

AT_ONCE = 8  # transcripts read and written at the same time
_UNSAFE = re.compile(r"[^\w.-]")


def _name(step: ResultsStep) -> str:
    return f"{_UNSAFE.sub('_', step.stage)}-{step.attempt}.md"


def _row(run: ResultsRun, missing: set[str]) -> str:
    scores = ", ".join(f"{name} {value:.3g}" for name, value in sorted(run.scores.items())) or "-"
    files = [f"{_name(s)} (could not be read)" if s.id in missing else f"`{run.id}/{_name(s)}`" for s in run.steps]
    if run.steps_left_out:
        files.append(f"{run.steps_left_out} earlier agent steps not written")
    cells = [
        run.id,
        run.arm,
        run.task_key,
        run.outcome or "-",
        f"${run.cost_usd:.2f}",
        f"{run.machine_seconds / 60:.1f} min",
        scores,
        ", ".join(files) or "none",
    ]
    return f"| {' | '.join(cell.replace('|', '/') for cell in cells)} |"


def index_of(found: ResultsRuns, missing: set[str]) -> str:
    """Return the index: one row per run, the newest first, with the files of its transcripts."""
    heads = ["run", "arm", "task", "outcome", "cost", "machine time", "scores", "transcripts"]
    lines = [
        "# The runs these results come from",
        "",
        (
            f"The newest ended runs first{', older ones left out' if found.more else ''}. Each transcript is one agent "
            f"step's, as JSON lines, at most {MAX_TRANSCRIPTS} of them, only the end of a long one."
        ),
        "",
        f"| {' | '.join(heads)} |",
        "|" + " --- |" * len(heads),
        *(_row(run, missing) for run in found.runs),
    ]
    return "\n".join([*lines, "" if found.runs else "\nNo run has ended yet.\n"])


class ResultsFileActivities:
    """The runs of a results chat's subject, from the API into the chat's workspace."""

    def __init__(self, runner: Runner, api_base_url: str, http_client: httpx.AsyncClient) -> None:
        self._runner = runner
        self._base = api_path(api_base_url)
        self._http = http_client

    @activity.defn(name=WRITE_RESULTS)
    async def write_results(self, spec: WriteResultsInput) -> WrittenResults:
        """Write the index and the transcripts (module docstring); return how many, and how many could not be read."""
        with bind_run(spec.run_id):
            url = f"{self._base}/runner/runs/{spec.run_id}/results"
            found = ResultsRuns.model_validate(accepted(f"run {spec.run_id}", await self._http.get(url)).json())
            slots = asyncio.Semaphore(AT_ONCE)

            async def written(run: ResultsRun, step: ResultsStep) -> str | None:
                async with slots:
                    text = await self._transcript(f"{url}/transcripts/{step.id}")
                    if text is None:
                        return step.id
                    source = f"the transcript of agent step {step.stage} #{step.attempt} of run {run.id}"
                    await self._write(spec.handle, untrusted_block(source, text), run.id, _name(step))
                return None

            steps = [(run, step) for run in found.runs for step in run.steps]
            results = await asyncio.gather(*(written(run, step) for run, step in steps))
            missing = {step_id for step_id in results if step_id is not None}
            await self._write(spec.handle, index_of(found, missing), INDEX_FILE)
            log.info("results_written", runs=len(found.runs), transcripts=len(steps) - len(missing))
        return WrittenResults(runs=len(found.runs), transcripts=len(steps) - len(missing), missing=len(missing))

    async def _transcript(self, url: str) -> str | None:
        """Return the transcript's text; None when it cannot be read: the index says so, and the others are written."""
        try:
            response = await self._http.get(url)
        except httpx.HTTPError as exc:
            log.warning("results_transcript_unread", url=url, error=str(exc))
            return None
        if response.is_success:
            return response.text
        log.warning("results_transcript_unread", url=url, status=response.status_code)
        return None

    async def _write(self, handle: WorkspaceHandle, text: str, *parts: str) -> None:
        path = root_path(self._runner, handle, RESULTS_DIR, *parts)
        try:
            await write_bytes(self._runner, handle, path, text.encode("utf-8"))
        except RunnerError as exc:
            msg = f"writing {'/'.join(parts)} in the workspace failed: {exc}"
            raise ApplicationError(msg) from exc  # retried: the runner may be busy
