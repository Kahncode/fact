"""
The command that checks a project's `.fact/` (`python -m fact.sdk.check`), as a run's `fact_check` check runs it.

In fact's own repository (the home repository whose role is `factory`) it is the workspace's own SDK, so a change to
the SDK and the workflows that use it pass together. Any other project runs it with `uvx` from fact `main`, the
version a change targets until 1.0 (there are no tags before then), as its CI does through `.github/actions/check`.

The factory's own sessions (AI edit's `Script` steps) run `fact-check` and `fact-scaffold` by name
instead (`FACT_TOOLS`): the run's worker resolves them to its own fact version's, installed on the runner ahead
(`fact.worker.fact_tools`), never fetched during a turn.

A person's own coding agent, in its own repository, runs it with nothing of fact installed: `check_line` is the one
command, with only `uv` (which also fetches Python), at a commit of fact's public repository. Onboarding's prompt names
it (`fact.api.routers.project_onboarding`), and `GET /api/v1/version` gives it at the factory's own commit, beside
`agent_docs_url`, the docs for agents of the factory's fact version on sofact.dev (`docs/spec/site.md`, Docs).
"""

FACT_CHECK = "fact_check"  # the check's name among a `Checks` step's (`fact.core.step_inputs.Check`)
FACTORY_ROLE = "factory"  # the role of fact's own repository in its `.fact/project.yaml`
FACT_GIT = "https://github.com/Kahncode/fact"
FACT_REF = "main"
PYTHON = "3.15"
AGENT_DOCS = "https://sofact.dev/docs/agents"  # the docs for agents, one folder per fact version (`site/README.md`)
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
    Return `check_command` at `ref` as one line a person or an agent pastes into a shell.

    Only the requirement holds spaces, so it alone is quoted, with double quotes, which bash, zsh, PowerShell and
    cmd.exe all read as one argument; the other arguments are fact's own words.
    """
    argv = check_command(factory=False, ref=ref, fact_dir=fact_dir)
    return " ".join(f'"{arg}"' if " " in arg else arg for arg in argv)


def agent_docs_url(version: str) -> str:
    """Return the docs for agents of fact `version`, a URL that stays once that version's docs are published."""
    return f"{AGENT_DOCS}/{version}/"
