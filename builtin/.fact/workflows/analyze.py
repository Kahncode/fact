"""
Analyze: an agent analyses an experiment of a project, or one comparison of setups, and says what to do next.

`docs/spec/experiments.md`, Experiments (Analysis is an agent); `docs/spec/benchmarks.md`, Results (The report). A
built-in workflow: its run is the project's own, on the project's runner and pool, at its cost, in a light workspace of
its home, which the agent reads to see what a variant changes. Its task says what it analyses:

- `fact:<project>/analyze-<experiment>`, started by Analyze on the experiment's page or by its `analyze` cron. It reads
  the experiment (`analysed_experiment`: its description, its exposed live runs per arm with their built-in measures and
  scores, medians with bootstrap intervals, split by work type and complexity, and sampled transcripts of each arm) and
  answers an `ExperimentReport`: recommendation (continue, ship or drop), confidence, summary and the report.
- `fact:<project>/analyze-comparison.<id>`, started once a comparison's runs all ended and were scored, or by Analyze on
  one that was stopped. It reads the comparison (`analysed_comparison`: each setup's results over every task and per task,
  the tasks left out, its runs and sampled transcripts) and answers a `ComparisonReport`: best setup, the
  ranking of every setup, one line, the report, and the next step (none for a comparison of runner pools alone, but to
  run more).

Each is one read-only `Agent` session whose answer is recorded as the run's `report` output, which the page shows, and
one notification says what it recommends and why, whoever started it. A person decides.
"""

from fact.sdk import (
    Agent,
    ComparisonData,
    ComparisonReport,
    ExperimentReport,
    RunOutcome,
    RunResult,
    Workflow,
    analysis_context,
    claude_code,
    comparison_context,
    ranking_problem,
    workflow,
)

AGENT_TOOLS = ("Read", "Glob", "Grep")  # reads the home's `.fact/`: no edit, no shell
# what a report recommends, in words, for the notification's title
EXPERIMENT_ADVICE = {"continue": "keep it running", "ship": "ship it", "drop": "drop it"}
COMPARISON_ADVICE = {
    "ship": "ship it",
    "try_live": "try it on live runs",
    "run_more": "run more to be sure",
    "drop": "drop the experiment",
}
RANKINGS = 2  # sessions a comparison's report gets to rank every setup


@workflow("analyze")
class Analyze(Workflow):
    light_workspace = True  # the agent reads the home's files, nothing of it runs
    harness = claude_code(model="opus", tools=AGENT_TOOLS)

    analyze = Agent(
        "Analyze the experiment",
        description="Reads the experiment's results and recommends to continue, ship or drop it.",
        prompt="analyze",
        answer=ExperimentReport,
        pr_text=False,
        writes=False,
        ask=False,
    )
    analyze_comparison = Agent(
        "Report on the comparison",
        description="Reads the comparison's results, ranks the setups and says what to do next.",
        prompt="analyze_comparison",
        answer=ComparisonReport,
        pr_text=False,
        writes=False,
        ask=False,
    )

    async def steps(self) -> RunResult | None:
        comparison = await self.analysed_comparison()
        if comparison is not None:
            return await self.report_comparison(comparison)
        data = await self.analysed_experiment()
        result = await self.analyze(analysis_context(data))
        if result.answer is not None:
            report = result.answer
            await self.record_report(report)
            advice = EXPERIMENT_ADVICE[report.recommendation]
            await self.notify(f"Experiment {data.experiment}: {advice}", report.summary)
        return None

    async def report_comparison(self, data: ComparisonData) -> RunResult | None:
        """Record the agent's report; one that does not rank every setup is asked for once more, then fails the run."""
        context, problem = comparison_context(data), None
        for _ in range(RANKINGS):
            again = f"\n\n## Your last answer was refused\n\n{problem}" if problem else ""
            result = await self.analyze_comparison(context + again)
            if result.answer is None:
                return None
            problem = ranking_problem(result.answer, data)
            if problem is None:
                await self.record_report(result.answer)
                await self._tell_comparison(data, result.answer)
                return None
        return RunResult(outcome=RunOutcome.FAILED, summary=f"The report did not fit the comparison: {problem}")

    async def _tell_comparison(self, data: ComparisonData, report: ComparisonReport) -> None:
        """Say which setup came first and what to do next."""
        compared = f"Comparison {data.comparison}" + (f" of {data.experiment}" if data.experiment else "")
        advice = f", {COMPARISON_ADVICE[report.next_step]}" if report.next_step else ""
        await self.notify(f"{compared}: {report.best_setup} came first{advice}", report.summary)
