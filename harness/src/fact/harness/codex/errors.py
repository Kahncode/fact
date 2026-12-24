"""Why a Codex session cannot start."""


class HarnessError(RuntimeError):
    """The session cannot start (no `codex`, a refused sandbox): the result says `error`."""


class CredentialError(HarnessError):
    """Nothing to sign in with: the result says `credential_error`."""
