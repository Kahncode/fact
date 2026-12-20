"""The error of a session's commit (Commit plan, Open PR) that did not finish (`fact.sdk.planning`)."""


class CommitError(Exception):
    """A commit that did not finish: said in the conversation, the session left open. `conflict`: the agent's to fix."""

    def __init__(self, message: str, *, conflict: bool = False) -> None:
        super().__init__(message)
        self.conflict = conflict
