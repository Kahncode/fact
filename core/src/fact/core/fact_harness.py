"""
The command that runs one of the harnesses fact ships (`fact-harness <name>`) in a run's sandbox.

The harness is of the run's own factory version, so a run always uses the adapter matching its SDK: `uvx` installs
`fact-harness` from fact's repository at the factory SHA the worker runs (`fact.core.factory_sha`). In fact's own
repository (the home repository whose role is `factory`) it is the workspace's own, as `fact.core.fact_check` runs
the workspace's SDK, so a change to a harness is used by the run that makes it, except while that clone holds
unmerged paths (a merge stopped on conflicts): then it is the factory SHA's, so the session resolving them can start.
"""

from fact.core.fact_check import FACT_GIT, FACT_REF, PYTHON

FACT_HARNESSES = frozenset({"claude-code", "codex", "pi"})  # the harnesses `fact-harness` ships, by name


def harness_command(name: str, *, factory_clone: str | None = None, ref: str = FACT_REF) -> list[str]:
    """Return the argv running harness `name`: the clone's own with `factory_clone` (fact's own repo), else at `ref`."""
    if factory_clone is not None:
        return ["uv", "run", "--project", factory_clone, "fact-harness", name]
    source = f"fact-harness @ git+{FACT_GIT}@{ref}#subdirectory=harness"
    return ["uvx", "--python", PYTHON, "--from", source, "fact-harness", name]
