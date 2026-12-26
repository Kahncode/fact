"""
The runs a results chat's agent reads (`docs/as-built/builtin-workflows.md`): listed by the API, written in its workspace.

The `write_results` activity gets the subject's newest runs (`GET /runner/runs/{id}/results`, `ResultsRuns`) and the end
of each listed transcript (`GET .../results/transcripts/{step_id}`, text), and writes them under `RESULTS_DIR` of the
workspace, beside the clones: `runs.md`, the index, and `<run id>/<stage>-<attempt>.md`, one file per agent step. Only
counts go back to the workflow.
"""

from fact.core.types import WorkspaceHandle
from pydantic import BaseModel, ConfigDict, Field

RESULTS_DIR = "results"  # beside the clones in the workspace, outside every repository
INDEX_FILE = "runs.md"
MAX_RUNS = 60  # the subject's newest runs listed
MAX_TRANSCRIPTS = 100  # of them all: each run's last agent steps first
TRANSCRIPT_BYTES = 100_000  # the end of each, cut with a notice


class ResultsStep(BaseModel):
    """An agent step of a run whose transcript the chat's agent may read."""

    id: str
    stage: str
    attempt: int


class ResultsRun(BaseModel):
    """One ended run of the chat's subject."""

    id: str
    arm: str  # a variant's name, or `default`
    task_key: str
    outcome: str | None = None
    cost_usd: float
    machine_seconds: float
    scores: dict[str, float] = Field(default_factory=dict)
    steps: list[ResultsStep] = Field(default_factory=list)  # those with a transcript to write, in the order they ran
    steps_left_out: int = 0  # agent steps past `MAX_TRANSCRIPTS`


class ResultsRuns(BaseModel):
    """The newest ended runs of a results chat's subject, the newest first."""

    runs: list[ResultsRun]
    more: bool = False  # it has older runs than these


class WriteResultsInput(BaseModel):
    """`write_results`: write what results chat run `run_id` is about in its workspace."""

    model_config = ConfigDict(frozen=True)

    run_id: str
    handle: WorkspaceHandle


class WrittenResults(BaseModel):
    """What `write_results` wrote: counts alone, never what a transcript says."""

    model_config = ConfigDict(frozen=True)

    runs: int = 0
    transcripts: int = 0
    missing: int = 0  # transcripts that could not be read, as the index says
