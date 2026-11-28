"""
The command that checks a project's `.fact/` (`python -m fact.sdk.check`), as a run's `fact_check` check runs it.

In fact's own repository (the home repository whose role is `factory`) it is the workspace's own SDK, so a change to
the SDK and the workflows that use it pass together. Any other project runs it with `uvx` from fact `main`, the
version a change targets until 1.0 (there are no tags before then), as its CI does through `.github/actions/check`.
"""

FACT_CHECK = "fact_check"  # the check's name among a `Checks` step's (`fact.core.activity_inputs.Check`)
FACTORY_ROLE = "factory"  # the role of fact's own repository in its `.fact/project.yaml`
FACT_GIT = "https://github.com/Kahncode/fact"
FACT_REF = "main"
PYTHON = "3.15"


def check_command(*, factory: bool, ref: str = FACT_REF, fact_dir: str = ".fact") -> list[str]:
    """Return the argv that checks `fact_dir`: the workspace's SDK in fact's own repository, else fact at `ref`."""
    if factory:
        return ["uv", "run", "python", "-m", "fact.sdk.check", fact_dir]
    source = f"fact-sdk @ git+{FACT_GIT}@{ref}#subdirectory=sdk"
    return ["uvx", "--python", PYTHON, "--from", source, "fact-check", fact_dir]
