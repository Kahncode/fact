"""A project's `default_branch_red` cases: one per repository whose default branch is red (`fact.api.project_problems`)."""

from fact.api.project_problem_model import ProblemCase, ProblemLink, ProblemState, ProjectProblem, RedBranch
from fact.core.enums import NotificationSeverity, NotificationType

DEFAULT_BRANCH_RED = f"{NotificationType.DEFAULT_BRANCH_RED}:"  # `default_branch_red:<project>:<owner/repo>`
SHORT_SHA = 7


def red_branch_problems(state: ProblemState) -> list[ProjectProblem]:
    """One warning per red repository: informational, it asks nothing and leaves once the branch is green."""
    return [
        ProjectProblem(
            case=ProblemCase.DEFAULT_BRANCH_RED,
            severity=NotificationSeverity.WARNING,
            title=f"{red.repo}: {red.branch} is red",
            headline=f"`{red.branch}` is red in {red.repo}",
            checks=[ProblemLink(text=c.get("name", ""), url=c.get("url") or None) for c in red.failed],
            commit=ProblemLink(text=red.sha[:SHORT_SHA], url=_commit_url(red)),
            detail=_detail(red),
            dedupe_key=f"{DEFAULT_BRANCH_RED}{state.project}:{red.repo}",
        )
        for red in state.red_branches
    ]


def _commit_url(red: RedBranch) -> str:
    return f"https://github.com/{red.repo}/commit/{red.sha}"


def _detail(red: RedBranch) -> str:
    """Name the commit and list each failed check with its link, as the Inbox shows a body (plain text, links)."""
    lines = [
        f"Commit {red.sha[:SHORT_SHA]} on {red.branch} of {red.repo} failed these checks ({_commit_url(red)}):",
        "",
    ]
    lines += [f"- {c.get('name', '')}: {c['url']}" if c.get("url") else f"- {c.get('name', '')}" for c in red.failed]
    lines += ["", "This item leaves the inbox once the branch is green again."]
    return "\n".join(lines)
