"""The handoff note a run leaves at its end for the next run of its task, as markdown, worded by how it ended."""

from fact.core.activity_contract import HandoffInput
from fact.core.enums import RunOutcome

HANDOFF_HEADING = "## Handoff from the previous run"
# how the note says the run ended, after "which" in its heading and after the run in its first line
ENDED: dict[RunOutcome, str] = {
    RunOutcome.STOPPED: "was stopped",
    RunOutcome.FAILED: "failed",
    RunOutcome.NEEDS_HUMAN: "ended needs_human",
    RunOutcome.NOTHING_TO_DO: "ended nothing_to_do",
    RunOutcome.SUCCEEDED: "succeeded",
}


def render_handoff(spec: HandoffInput) -> str:
    """Render the note: how and why the run ended, its last stage, last pushed commits, PRs and agent step summaries."""
    ended = ENDED.get(spec.outcome, f"ended {spec.outcome}")
    why = spec.summary.strip() or ("no reason given" if spec.outcome == RunOutcome.STOPPED else "no summary given")
    stage = f"`{spec.stage_id}` (attempt {spec.attempt})" if spec.stage_id else "none: it had not started a step"
    lines = [
        f"{HANDOFF_HEADING}, which {ended}",
        "",
        f"A previous run of {spec.task.key} (`{spec.run_id}`) {ended}: {why}",
        "",
        (
            "Its branch is kept: your workspace starts from it, with every commit that run made (each step that"
            " writes pushes the branch at its end), unfinished or broken ones included. Check `git log` before you"
            " start, build on the work that is good rather than rewriting it, and finish the task."
        ),
        "",
        f"- Last stage reached: {stage}",
    ]
    for repo, sha in sorted(spec.pushed.items()):
        wip = " (a WIP commit: a step's uncommitted work, below)" if spec.wip.get(repo) == sha else ""
        lines.append(f"- Last pushed in {repo}: `{sha}`{wip}")
    if spec.prs:
        lines.append("- Its PRs, reused by this run while open: " + ", ".join(pr.url for pr in spec.prs))
    lines.append("")
    if wip := sorted(f"`{sha}` in {repo}" for repo, sha in spec.wip.items() if spec.pushed.get(repo) == sha):
        lines.extend(
            [
                (
                    f"Its last commit ({', '.join(wip)}) is WIP: a step that did not pass left that work uncommitted,"
                    " and fact committed it as it was (`wip: ...`). It is unfinished, not a finished step: read its"
                    " diff (`git show`), check what it does, then build on it and finish it."
                ),
                "",
            ]
        )
    if not spec.steps:
        lines.append("It ran no agent session.")
    for step in spec.steps:
        lines.extend([f"### {step.stage_id} (attempt {step.attempt}): {step.outcome}", "", step.summary.strip(), ""])
    return "\n".join(lines).rstrip() + "\n"
