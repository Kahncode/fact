"""The handoff note a stopped run leaves for the next run of its task, as markdown."""

from fact.core.activity_contract import HandoffInput

HANDOFF_HEADING = "## Handoff from a stopped run"


def render_handoff(spec: HandoffInput) -> str:
    """Render the note: why the run was stopped, the last stage, last pushed commits, PRs and each agent step's summary."""
    stage = f"`{spec.stage_id}` (attempt {spec.attempt})" if spec.stage_id else "none: it had not started a step"
    lines = [
        HANDOFF_HEADING,
        "",
        f"A previous run of {spec.task.key} (`{spec.run_id}`) was stopped so the task could restart on newer code.",
        (
            "Its branch is kept: your workspace starts from it, with every commit that run made (each step that"
            " writes pushes the branch at its end), unfinished or broken ones included. Check `git log` before you"
            " start, build on the work that is good rather than rewriting it, and finish the task."
        ),
        "",
        f"- Reason: {spec.reason or 'none given'}",
        f"- Last stage reached: {stage}",
    ]
    for repo, sha in sorted(spec.pushed.items()):
        lines.append(f"- Last pushed in {repo}: `{sha}`")
    if spec.prs:
        lines.append("- Open PRs, reused by this run: " + ", ".join(pr.url for pr in spec.prs))
    lines.append("")
    if not spec.steps:
        lines.append("It ran no agent session.")
    for step in spec.steps:
        lines.extend([f"### {step.stage_id} (attempt {step.attempt}): {step.outcome}", "", step.summary.strip(), ""])
    return "\n".join(lines).rstrip() + "\n"
