"""Why a push did not go through (`fact.worker.git_push`), each as its own error, since each ends differently."""

from collections.abc import Sequence

from fact.core.payload_text import cut_text
from fact.worker.push_check import PushFinding

LISTED_MAX_BYTES = 1200  # of the files a `PushTooLargeError` names, so its message fits a run's summary


class PushError(RuntimeError):
    """`git push`, `git lfs push` or a git query in the clone failed."""


class PushRefusedError(PushError):
    """The branch must not be pushed, such as the repository's default branch."""


class PushSecretError(PushError):
    """
    The pushed commits hold a secret the runner holds (`fact.worker.push_check`): nothing was pushed.

    The commits stay in the clone. The message names each commit, file and line and the secret by name, never its value.
    """

    def __init__(self, branch: str, findings: Sequence[PushFinding]) -> None:
        listed = "; ".join(str(finding) for finding in findings)
        super().__init__(
            f"refusing to push {branch!r}: the commits hold a secret fact holds ({listed}); nothing was pushed, the"
            " commits stay in the workspace: remove the secret from them by hand, and rotate it"
        )
        self.branch = branch
        self.findings = tuple(findings)


class PushTooLargeError(PushError):
    """
    GitHub refused the push for files over its size limit (`GH001`): no later push of the branch can pass.

    `files` holds each file with its size and `limit` the limit, all as GitHub wrote them.
    """

    def __init__(self, branch: str, files: Sequence[tuple[str, str]], limit: str) -> None:
        listed = cut_text("; ".join(f"{path} ({size})" for path, size in files), LISTED_MAX_BYTES)
        super().__init__(
            f"GitHub refused {branch!r} for files over the size limit of {limit}: {listed}. The commits since the last"
            " push are not on the branch. Do not commit such a file"
        )
        self.branch = branch
        self.files = tuple(files)
        self.limit = limit


class PushRejectedError(PushError):
    """
    The remote refused the push as not a fast-forward: its branch holds commits the clone does not build on.

    fact never force-pushes, so that is someone else's push (a foreign head), never a failure to retry.
    `remote_head` is the commit the remote branch is at, when it could be read.
    """

    def __init__(self, branch: str, remote_head: str | None) -> None:
        at = f"`{remote_head}`" if remote_head else "a commit this run did not push"
        super().__init__(f"the remote refused {branch!r} as not a fast-forward: it is at {at}")
        self.branch = branch
        self.remote_head = remote_head
