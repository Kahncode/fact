"""
The command that checks a project's `.fact/` (`python -m fact.sdk.check`), as a run's `fact_check` check runs it.

In fact's own repository (the home repository whose role is `factory`) it is the workspace's own SDK, so a change to
the SDK and the workflows that use it pass together. Any other project runs it with `uvx` from fact `main`, the
version a change targets until 1.0 (there are no tags before then), as its CI does through `.github/actions/check`.

Onboarding's prompt names the same command as one line for the person's agent to paste (`check_line`).

The factory's own sessions (AI edit's `Script` steps) run `fact-check` and `fact-scaffold` by name
instead (`FACT_TOOLS`): the run's worker resolves them to its own fact version's, installed on the runner ahead
(`fact.worker.fact_tools`), never fetched during a turn.
"""

import shlex

FACT_CHECK = "fact_check"  # the check's name among a `Checks` step's (`fact.core.step_inputs.Check`)
FACTORY_ROLE = "factory"  # the role of fact's own repository in its `.fact/project.yaml`
FACT_GIT = "https://github.com/Kahncode/fact"
FACT_REF = "main"
PYTHON = "3.15"
# fact's SDK commands a `Script` names alone (`run=["fact-check", ".fact"]`): run at the worker's own fact version
FACT_TOOLS = frozenset({"fact-check", "fact-scaffold"})


def sdk_source(ref: str) -> str:
    """Return the requirement installing `fact-sdk` (`fact-check`, `fact-scaffold`) from fact's repository at `ref`."""
    return f"fact-sdk @ git+{FACT_GIT}@{ref}#subdirectory=sdk"


def check_command(*, factory: bool, ref: str = FACT_REF, fact_dir: str = ".fact") -> list[str]:
    """Return the argv that checks `fact_dir`: the workspace's SDK in fact's own repository, else fact at `ref`."""
    if factory:
        return ["uv", "run", "python", "-m", "fact.sdk.check", fact_dir]
    return ["uvx", "--python", PYTHON, "--from", sdk_source(ref), "fact-check", fact_dir]


def check_line(ref: str, fact_dir: str = ".fact") -> str:
    """
    Return the command that checks `fact_dir` with fact at `ref`, as one line for a person's shell (onboarding's prompt).

    Each argument is single-quoted where it needs it (`shlex.join`), which a POSIX shell and PowerShell both read as is.
    """
    return shlex.join(check_command(factory=False, ref=ref, fact_dir=fact_dir))
