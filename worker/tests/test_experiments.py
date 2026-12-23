"""
`self.experiment(name)`: the run's variant or None, one exposure per declared experiment, replayed without a second.

An experiment the project does not declare (one a base's code reads) gives None and records nothing.
"""

import re
from pathlib import Path

from experiment_workflows import ExperimentFakes, ReadsExperiments
from fact.core.experiments import Assignment
from fact.core.types import RunResult
from fact.worker.loader import sandbox_runner
from standard_env import WORKFLOW_QUEUE
from standard_fakes import FakeActivities
from standard_harness import workers
from standard_inputs import run_input
from temporal_env import time_skipping_env
from temporalio.client import WorkflowHistory
from temporalio.contrib.pydantic import pydantic_data_converter
from temporalio.worker import Replayer

SOURCES = [Path(__file__).parents[1] / "src", Path(__file__).parents[2] / "harness" / "src"]
GONE = re.compile(
    r"run_experiments|fact-experiments|EXPERIMENTS_HEADER|ExperimentsInterceptor|\w\)?\.experiments\b(?![ .\w]*import)"
)
# a run's experiments read off anything (`run.experiments`, `input.experiments`); a module path is not a read


async def test_experiment_returns_the_variant_or_none_and_records_one_exposure_each() -> None:
    fakes, experiments = FakeActivities(), ExperimentFakes()
    run = run_input("run-exp").model_copy(
        update={
            "experiments": {"greeting": Assignment(variant="formal", payload={"tone": "formal"})},
            "declared_experiments": ["greeting", "tone"],  # not `elsewhere`
        }
    )
    env = await time_skipping_env()
    async with workers(env.client, fakes, ReadsExperiments, real=[experiments.record_exposure]):
        handle = await env.client.start_workflow(
            ReadsExperiments.run, run, id="run-exp", task_queue=WORKFLOW_QUEUE, result_type=RunResult
        )
        result = await handle.result()
        history = await handle.fetch_history()

    assert result.summary == "['formal', 'formal', None, None]"
    assert [(e.experiment, e.variant) for e in experiments.exposures] == [("greeting", "formal"), ("tone", "default")]
    assert all(e.run_id == "run-exp" for e in experiments.exposures)

    replayer = Replayer(
        workflows=[ReadsExperiments], data_converter=pydantic_data_converter, workflow_runner=sandbox_runner()
    )
    await replayer.replay_workflow(WorkflowHistory.from_json("run-exp", history.to_json()))
    assert len(experiments.exposures) == 2  # noqa: PLR2004 - the replay recorded nothing


def test_nothing_outside_workflow_code_reads_experiments() -> None:
    found = [
        f"{path}: {line.strip()}"
        for root in SOURCES
        for path in root.rglob("*.py")
        for line in path.read_text(encoding="utf-8").splitlines()
        if GONE.search(line) and not line.lstrip().startswith(("from ", "import ", "Experiments'"))
    ]
    assert found == []
