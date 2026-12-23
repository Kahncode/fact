"""
Analyze: an agent analyses an experiment of a project and recommends continue, ship or stop.

`docs/spec/experiments.md`, Experiments (Analysis is an agent). A built-in workflow: its run is the project's own, of the
experiment's analysis task `fact:<project>/analyze-<experiment>`, started by Analyze on the experiment's page or by its
`analyze` cron, on the project's runner and pool, at its cost, in a light workspace of its home, which the agent reads
to see what the variant changes.

It reads the experiment (`analysed_experiment`: its description, its exposed live runs per arm with their built-in
measures and scores, medians with bootstrap intervals, split by work type and complexity, and sampled transcripts of
each arm), gives it to one read-only `Agent` session on fact's prompt `analyze`, and records the agent's answer
(`ExperimentReport`: recommendation, confidence, summary and the report) as the run's `report` output, which the
experiment's page shows. A person decides: Ship or Stop open AI edit seeded with the report.
"""

from fact.sdk import Agent, ExperimentReport, Workflow, analysis_context, claude_code, workflow

AGENT_TOOLS = ("Read", "Glob", "Grep")  # reads the home's `.fact/`: no edit, no shell


@workflow("analyze")
class Analyze(Workflow):
    light_workspace = True  # the agent reads the home's files, nothing of it runs
    harness = claude_code(model="opus", tools=AGENT_TOOLS)

    analyze = Agent(
        "Analyze the experiment", prompt="analyze", answer=ExperimentReport, pr_text=False, writes=False, ask=False
    )

    async def steps(self) -> None:
        data = await self.analysed_experiment()
        result = await self.analyze(analysis_context(data))
        if result.answer is not None:
            await self.record_report(result.answer)
