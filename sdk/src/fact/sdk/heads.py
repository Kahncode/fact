"""
The heads a run owns, a component of the run: a task branch holding a commit fact did not push ends the run.

fact never builds on, overwrites or merges a commit it did not push (`docs/spec/14-dogfooding-and-safety.md`). The run's
own commits are everything it pushed (`Run.pushed_heads`: PR pushes, checkpoints, a planning commit's land) and the head
of each task branch when the run first prepared its workspace (`start`): a resumed branch's earlier work, a previous
run's or a person's between runs, is where the run starts. A head outside them means someone else pushed to the branch
during the run: the run ends `needs_human` at once, naming the repository, the branch, the commit and its author, and
the task is held as for any `needs_human` end. A person always acts; fact never adopts the push.

Every place fact reads a task branch's or a PR's head checks it here: a fresh workspace after a long wait (`prepared`,
the remote branch before any step runs on it), each `wait_for_ci` poll and each `wait_for_review` round (the PR's head as
GitHub reads it, `check`), and a review event before fact acts on it (`check_pr`). A checkpoint's push refused as not a
fast-forward is the same end (`fact.sdk.checkpoints`).

`HeadSteps` uses the run's `input` and `pushed_heads`; `start` is workflow state, rebuilt by replay after a restart.
"""

from typing import TYPE_CHECKING

from temporalio import workflow

with workflow.unsafe.imports_passed_through():
    from fact.core.types import BranchHead, PRRef, WorkspaceHandle
    from fact.sdk.component import Component
    from fact.sdk.outcomes import RunEnded, needs_human

if TYPE_CHECKING:
    from fact.sdk.run import Run


def taken_over(what: str) -> RunEnded:
    """Return the run's end once a task branch holds a commit this run did not push: `what` says which."""
    return needs_human(f"{what}: the branch was taken over")


class HeadSteps(Component):
    def __init__(self, run: Run) -> None:
        super().__init__(run)
        self.started = False  # the run prepared a workspace with its clones once: `start` holds the heads then
        self.start: dict[str, str] = (
            {}
        )  # full name -> its task branch's head at that first prepare (absent: not pushed)

    def owned(self) -> list[str]:
        """Every commit that is the run's own, sorted: what it pushed and the task branches' heads it started from."""
        return sorted(self.run.pushed_heads | set(self.start.values()))

    def check(self, head: BranchHead) -> None:
        """End the run `needs_human` if `head` is not one of the run's own commits."""
        if head.sha in self.owned():
            return
        author = f" by {head.author}" if head.author else ""
        what = f"{head.repo}: the branch {head.branch} has a commit fact did not push, `{head.sha}`{author}"
        raise taken_over(what)

    def check_pr(self, pr: PRRef, head: BranchHead | None = None) -> None:
        """End the run `needs_human` if the PR's head (`head` as read, else `pr.head_sha`) is not the run's own."""
        branch = next((r.branch for r in self.run.input.repos if r.full_name == pr.repo), "")
        self.check(head or BranchHead(repo=pr.repo, branch=branch, sha=pr.head_sha))

    def prepared(self, handle: WorkspaceHandle) -> None:
        """
        Note the task branches' heads of the run's first workspace; check those of every later one.

        A later workspace is a fresh one after a long wait, prepared from the remote branches: one holding a commit the
        run did not push ends the run before any step runs on it.
        """
        heads = handle.remote_heads
        if not self.started:
            self.started = True
            self.start = {name: head.sha for name, head in heads.items()}
            return
        for head in heads.values():
            self.check(head)
