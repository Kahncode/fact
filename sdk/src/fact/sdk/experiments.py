"""
Experiments, a component of the run (`docs/spec/experiments.md`, Experiments).

Workflow code reads an experiment only through `self.experiment(name)` (`ExperimentSteps.experiment`), called where it
branches: it returns the run's `Assignment` (variant and payload) or None for the default, from `RunInput.experiments`.
The first call per experiment records the run's *exposure*, its arm and the stage it had reached, through the
`record_exposure` control activity (best effort, as all bookkeeping): the experiment names it has seen are workflow
state, so a replay records nothing twice, and a second call records nothing. A base's code may read an experiment
(fact's own `standard` reads `coder`): in a project that does not declare it (`RunInput.declared_experiments`), the
call returns None and records no exposure, so the experiment never shows in that project's Experiments view. Nothing outside workflow code reads a
run's experiments: a step, a harness or a `Script` gets what the workflow passes it.

fact's built-in `analyze` workflow reads what it analyses (`analysed`, the `read_experiment` control activity: the
experiment of its task, its exposed runs per arm and sampled transcripts; or `analysed_comparison`, `read_comparison`,
when its task is a comparison's) and records its report as the run's `report` output (`record_report`).
"""

from typing import TYPE_CHECKING

from temporalio import workflow

with workflow.unsafe.imports_passed_through():
    from fact.core.activity_contract import READ_COMPARISON, READ_EXPERIMENT, RECORD_EXPOSURE
    from fact.core.comparison_data import ComparisonData, ComparisonReport, ReadComparisonInput
    from fact.core.enums import OutputType
    from fact.core.experiment_stats import ExperimentData, ReadExperimentInput
    from fact.core.experiments import REPORT_KEY, Assignment, ExperimentReport, RecordExposureInput, variant_of
    from fact.core.tasks import analysed_comparison_id
    from fact.core.types import RunOutput
    from fact.sdk.component import Component

if TYPE_CHECKING:
    from fact.sdk.run import Run


class ExperimentSteps(Component):
    """The run's experiments: the variant it got of each, and the exposures it recorded."""

    def __init__(self, run: Run) -> None:
        super().__init__(run)
        self.exposed: set[str] = set()  # the experiments whose exposure the run recorded (or tried to)

    async def experiment(self, name: str) -> Assignment | None:
        """
        Return the run's variant of experiment `name` (None: the default); the first call records the exposure.

        An experiment the project does not declare gives the default and records nothing.
        """
        run_input = self.run.input
        if name not in run_input.declared_experiments:
            return None
        if name not in self.exposed:
            self.exposed.add(name)
            stage, _ = self.run.human.position()
            exposure = RecordExposureInput(
                run_id=run_input.run_id,
                experiment=name,
                variant=variant_of(run_input.experiments, name),
                stage=stage,
            )
            await self.run.record(RECORD_EXPOSURE, exposure)
        return run_input.experiments.get(name)

    async def analysed(self) -> ExperimentData:
        """Read the experiment the analysis run analyses: its declaration, its arms, its runs and sampled transcripts."""
        return await self.run.activity(
            READ_EXPERIMENT, ReadExperimentInput(run_id=self.run.input.run_id), ExperimentData
        )

    async def analysed_comparison(self) -> ComparisonData | None:
        """Read the comparison the analysis run reports on; None when its task is not a comparison's."""
        if analysed_comparison_id(self.run.input.task.key) is None:
            return None
        return await self.run.activity(
            READ_COMPARISON, ReadComparisonInput(run_id=self.run.input.run_id), ComparisonData
        )

    async def record_report(self, report: ExperimentReport | ComparisonReport) -> None:
        """Record the analysis's report as the run's `report` output, its state what it says to do."""
        state = report.next_step if isinstance(report, ComparisonReport) else report.recommendation
        output = RunOutput(output_type=OutputType.REPORT, key=REPORT_KEY, state=state, data=report.model_dump())
        await self.run.lifecycle.record_output(output)
