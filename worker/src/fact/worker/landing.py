"""
What a planning checkpoint landed on a default branch: the commits and their diff, kept on its `checkpoint` step.

The planning view's Spec tab shows them (`docs/spec/11-ui-and-notifications.md`, Planning view).
"""

from dataclasses import dataclass, field

from fact.core.types import cut_text
from fact.worker.workspace_git import WorkspaceGit

DIFF_MAX_BYTES = 200_000  # a landed diff kept on the checkpoint step, for the planning view's Spec tab


@dataclass(frozen=True)
class LandedCommit:
    sha: str
    subject: str


@dataclass(frozen=True)
class Landed:
    """
    What `land_on_default` did: the commit the default branch is at now, or the files a rebase conflict left.

    With a head, `commits` are the commits it landed, oldest first, and `diff` their whole change (cut with a notice
    past `DIFF_MAX_BYTES`), as the default branch had it before the push.
    """

    head: str | None = None
    conflict: list[str] = field(default_factory=list)
    commits: list[LandedCommit] = field(default_factory=list)
    diff: str = ""

    def output(self, repo: str) -> dict[str, object]:
        """Return the landing as its checkpoint step records it (`outputs.landed`): head, commits and diff."""
        commits = [{"sha": c.sha, "subject": c.subject} for c in self.commits]
        return {"repo": repo, "head": self.head, "commits": commits, "diff": self.diff}


async def landing(git: WorkspaceGit, base: str) -> tuple[list[LandedCommit], str]:
    """Read the commits of HEAD not on `base` and their change; nothing when git cannot say (the push goes on)."""
    code, lines = await git("log", "--reverse", "--format=%H%x1f%s", f"{base}..HEAD")
    commits = [LandedCommit(*line.split("\x1f", 1)) for line in lines if "\x1f" in line] if code == 0 else []
    code, lines = await git("diff", "--no-color", base, "HEAD")
    diff = cut_text("\n".join(lines), DIFF_MAX_BYTES) if code == 0 else ""
    return commits, diff
