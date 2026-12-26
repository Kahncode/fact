"""A small workflow on `Workflow` that reads experiments, and fakes of the experiment control activities."""

from fact.core.activity_contract import READ_COMPARISON, READ_EXPERIMENT, RECORD_EXPOSURE
from fact.core.comparison_data import ComparisonData, ReadComparisonInput
from fact.core.enums import RunOutcome
from fact.core.experiment_stats import ExperimentData, ReadExperimentInput
from fact.core.experiments import RecordExposureInput
from fact.core.types import RunResult
from fact.sdk import Workflow, workflow
from temporalio import activity


@workflow("reads_experiments")
class ReadsExperiments(Workflow):
    """Reads `greeting` twice, `tone` and `elsewhere` (a base's, say) once, and says what it got."""

    async def steps(self) -> RunResult:
        first = await self.experiment("greeting")
        again = await self.experiment("greeting")
        tone = await self.experiment("tone")
        elsewhere = await self.experiment("elsewhere")
        got = [a.variant if a else None for a in (first, again, tone, elsewhere)]
        return RunResult(outcome=RunOutcome.SUCCEEDED, summary=repr(got))


class ExperimentFakes:
    """The exposures recorded and the experiment an analysis reads."""

    def __init__(self, data: ExperimentData | None = None) -> None:
        self.exposures: list[RecordExposureInput] = []
        self.reads: list[ReadExperimentInput] = []
        self.data = data

    @activity.defn(name=RECORD_EXPOSURE)
    async def record_exposure(self, spec: RecordExposureInput) -> None:
        self.exposures.append(spec)

    @activity.defn(name=READ_EXPERIMENT)
    async def read_experiment(self, spec: ReadExperimentInput) -> ExperimentData:
        self.reads.append(spec)
        assert self.data is not None
        return self.data


class ComparisonFakes:
    """The comparison an analysis reads."""

    def __init__(self, data: ComparisonData) -> None:
        self.data = data

    @activity.defn(name=READ_COMPARISON)
    async def read_comparison(self, spec: ReadComparisonInput) -> ComparisonData:
        assert spec.run_id
        return self.data
