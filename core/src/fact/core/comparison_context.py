"""
The context a comparison's analysis agent reads (`fact.core.comparison_data.ComparisonData`, as markdown).

What was compared and how it ended, each setup's results over every task and per task, the tasks left out, the runs, then
the sampled transcripts. The tasks' titles and the transcripts are text an outsider or an agent wrote, so they go in as
untrusted data (`untrusted_block`); a transcript was cut by the API with a notice (`cut_text`).
"""

import json

from fact.core.comparison_data import ArmResult, ComparedMeasure, ComparisonData
from fact.core.payload_text import untrusted_block
from fact.core.setups import short_pool

_RELATIVE = "{:+.0%}"  # a cost's or a time's change
_DIFFERENCE = "{:+.3g}"  # a score's


def _cell(measure: ComparedMeasure | None, change: str) -> str:
    if measure is None:
        return "-"
    value = f"{measure.value:.4g}"
    if measure.change is None:
        return value
    return f"{value} ({change.format(measure.change)} on {measure.tasks} tasks)"


def _table(results: list[ArmResult]) -> list[str]:
    names = list(dict.fromkeys(name for arm in results for name in arm.scores))
    heads = ["setup", "succeeded", "cost_usd", "machine_seconds", *(f"score {name}" for name in names)]
    lines = [f"| {' | '.join(heads)} |", "|" + " --- |" * len(heads)]
    for arm in results:
        cells = [
            f"`{arm.setup}`",
            f"{arm.succeeded} of {arm.ended}",
            _cell(arm.cost_usd, _RELATIVE),
            _cell(arm.machine_seconds, _RELATIVE),
            *(_cell(arm.scores.get(name), _DIFFERENCE) for name in names),
        ]
        lines.append(f"| {' | '.join(cells)} |")
    return [*lines, ""]


def _asked(data: ComparisonData) -> list[str]:
    """Return what was compared, and how the comparison ended."""
    of = f"experiment `{data.experiment}`" if data.experiment else "runner pools"
    pools = "The project as it is, with no variant, compared on several runner pools: their machines and accounts."
    lines = [
        f"# Comparison {data.comparison} of {of} of project {data.project}",
        "",
        (data.description.strip() or "(The experiment has no description.)") if data.experiment else pools,
        "",
        "Setups to rank, each a variant or the default on one runner pool:",
        "",
        *(f"- `{each.name}`: `{each.variant}` on pool `{short_pool(each.pool)}`" for each in data.setups),
        "",
        f"The reference, which the others are compared with: `{data.reference}`.",
        f"Asked for: {data.runs_each} runs of each setup on each task. It ended `{data.ending}`."
        + (f" {data.end_reason}" if data.end_reason else ""),
    ]
    if data.experiment and not data.declared:
        lines.append("The project no longer declares the experiment, so there is nothing left to ship or try.")
    lines += [f"Payload of `{name}`: `{json.dumps(payload)}`" for name, payload in data.payloads.items() if payload]
    if data.too_few_runs:
        lines.append("fact counts too few ended runs of a setup to conclude.")
    if data.machines:
        each = ", ".join(f"`{name}` on `{machine}`" for name, machine in data.machines.items())
        lines.append(
            f"Setups of one pool ran mostly on different machines, so their machine times may show those: {each}."
        )
    lines.append(f"Scorers: {', '.join(data.scorers) or 'none'}.")
    left = ", ".join(f"`{name}` {count}" for name, count in data.unscored.items() if count)
    if left:
        lines.append(f"Runs without a score, of the {len(data.runs)} below: {left}.")
    return [*lines, ""]


def _tasks(data: ComparisonData) -> list[str]:
    counted = [task for task in data.tasks if task.left_out is None]
    out = [task for task in data.tasks if task.left_out is not None]
    lines = ["## Results per task", ""]
    for task in counted:
        lines += [f"### {task.key}", "", *_table(task.results)]
    lines += ["## Tasks left out", ""]
    lines += [f"- {task.key}: left out, it counts in no result. {task.left_out}" for task in out] or ["None."]
    titles = "\n".join(f"{task.key}: {task.title}" for task in data.tasks if task.title)
    if titles:
        lines += ["", "## The tasks' titles", "", untrusted_block("the benchmark tasks' titles", titles)]
    return [*lines, ""]


def comparison_context(data: ComparisonData) -> str:
    """Return what the analysis agent reads about the comparison, as markdown."""
    lines = [*_asked(data), "## Results over every task that counts", "", *_table(data.results), *_tasks(data)]
    lines += ["## Runs", ""]
    for run in data.runs:
        figures = {**run.measures, **run.scores}
        shown = ", ".join(f"{name} {value:.4g}" for name, value in figures.items())
        lines.append(f"- {run.run_id} (`{run.variant}`): {run.task_key}, {run.outcome or '?'}; {shown}")
    lines += ["", "## Sampled transcripts", ""]
    if not data.transcripts:
        lines.append("None could be read.")
    tasks = {run.run_id: run.task_key for run in data.runs}
    for sample in data.transcripts:
        source = (
            f"transcript of run {sample.run_id}, arm {sample.variant}, task {tasks.get(sample.run_id, '?')},"
            f" stage {sample.stage_id}"
        )
        lines += [untrusted_block(source, sample.text), ""]
    return "\n".join(lines)
