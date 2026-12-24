"""
The context an experiment's analysis agent reads (`fact.core.experiment_stats.ExperimentData`, as markdown).

The experiment's description and declaration, each arm's exposed runs with the median and bootstrap interval of each
measure and score, whole and by work type and complexity, then the sampled transcripts. A transcript is text an agent
wrote, so each goes in as untrusted data (`untrusted_block`), already cut by the API with a notice (`cut_text`).
"""

from fact.core.experiment_stats import ArmSummary, Estimate, ExperimentData
from fact.core.payload_text import untrusted_block


def _figure(value: float) -> str:
    return f"{value:.4g}"


def _estimate(got: Estimate) -> str:
    return f"{_figure(got.median)} [{_figure(got.low)}, {_figure(got.high)}] (n={got.n})"


def _table(arms: list[ArmSummary], read: str) -> list[str]:
    """Return a table of each measure or score (`read`: `measures` or `scores`) by arm."""
    names = sorted({name for arm in arms for name in getattr(arm, read)})
    if not names:
        return [f"No {read} recorded."]
    lines = ["| " + " | ".join(["", *(arm.variant for arm in arms)]) + " |", "|" + " --- |" * (len(arms) + 1)]
    for name in names:
        cells = [_estimate(got) if (got := getattr(arm, read).get(name)) else "-" for arm in arms]
        lines.append(f"| {name} | " + " | ".join(cells) + " |")
    return lines


def _splits(arms: list[ArmSummary], read: str, title: str) -> list[str]:
    lines = [f"### By {title}", ""]
    for arm in arms:
        for group, estimates in getattr(arm, read).items():
            values = ", ".join(f"{name} {_estimate(got)}" for name, got in estimates.items())
            lines.append(f"- {arm.variant}, {group}: {values or 'nothing recorded'}")
    return [*lines, ""]


def _unscored(data: ExperimentData) -> list[str]:
    """Say how many of the runs each scorer left without a score; nothing when every run has one."""
    left = ", ".join(f"`{name}` {count}" for name, count in data.unscored.items() if count)
    return [f"Runs without a score, of the {len(data.runs)} below: {left}."] if left else []


def analysis_context(data: ExperimentData) -> str:
    """Return what the analysis agent reads about the experiment, as markdown."""
    variants = ", ".join(f"`{name}` ({share:.0%})" for name, share in data.variants.items()) or "none declared now"
    lines = [
        f"# Experiment `{data.experiment}` of project {data.project}",
        "",
        data.description.strip() or "(It has no description.)",
        "",
        (
            f"Variants: {variants}; the other runs take `default`."
            + ("" if data.declared else " It is no longer declared: its history is in its runs.")
        ),
        f"Scorers: {', '.join(data.scorers) or 'none'}.",
        *_unscored(data),
        "",
        "## Arms",
        "",
        (
            "Exposed live runs that ended, per arm, with their outcomes. Each figure is a median with its 90% bootstrap"
            " interval and the number of runs."
        ),
        "",
    ]
    lines += [f"- `{arm.variant}`: {arm.runs} runs, outcomes {arm.outcomes or {}}" for arm in data.arms]
    lines += ["", "## Built-in measures", "", *_table(data.arms, "measures"), "", "## Scores", ""]
    lines += [*_table(data.arms, "scores"), ""]
    lines += _splits(data.arms, "by_work_type", "work type") + _splits(data.arms, "by_complexity", "complexity")
    lines += ["## Runs", ""]
    lines += [
        f"- {run.run_id} (`{run.variant}`, exposed at {run.stage or 'the start'}): {run.task_key},"
        f" {run.work_type or '?'}/{run.complexity or '?'}, {run.outcome or '?'}"
        for run in data.runs
    ]
    lines += ["", "## Sampled transcripts", ""]
    if not data.transcripts:
        lines.append("None could be read.")
    for sample in data.transcripts:
        source = f"transcript of run {sample.run_id}, arm {sample.variant}, stage {sample.stage_id}"
        lines += [untrusted_block(source, sample.text), ""]
    return "\n".join(lines)
