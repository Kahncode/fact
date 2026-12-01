"""acme's issues on a fake GitHub (`task_repo` lists them), served to every GitHub App the API process makes."""

from mirror_github import MirrorGitHub
from task_repo import DEEP, DONE, LATER, NEXT, WAITING

READY, FEATURE = "fact:ready", "type:feature"
CRITERIA = "\n\n## Acceptance criteria\n\n- [ ] it works\n"


def acme_issues() -> MirrorGitHub:
    """#1 done; #4 and #5 ready; #6 ready, complex, depending on #1; #7 ready, waiting on #6."""
    github = MirrorGitHub()
    github.add(DONE, FEATURE, state="closed", reason="completed", closed=1)
    github.add(NEXT, READY, FEATURE, body="Do it." + CRITERIA)
    github.add(LATER, READY, FEATURE, body="Do it." + CRITERIA)
    github.add(DEEP, READY, FEATURE, "complexity:complex", body=f"Depends on #{DONE}" + CRITERIA)
    github.add(WAITING, READY, FEATURE, body=f"Depends on #{DEEP}" + CRITERIA)
    return github
