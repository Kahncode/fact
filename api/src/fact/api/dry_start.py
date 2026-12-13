"""
A dry run's start (`fact.core.dry_run`): `start_task(..., dry=DryStart(base_sha))`, for the factory's own callers.

A dry run names the commit each repository of its workspace starts at (`RepoCheckout.base_sha`), a full SHA, never a
ref: what it measures is the workflow on a fixed start, whatever the default branch did since. No UI or public route
starts one yet; benchmarks and scoring runs will (`docs/spec/21-experiments-and-benchmarks.md`).
"""

from dataclasses import dataclass, field

from fact.api.run_start import FoundTask, Subject
from fact.core.dry_run import is_sha
from fact.core.types import RunInput
from fastapi import HTTPException, status


@dataclass(frozen=True)
class DryStart:
    """A dry run's start: the commit each repository starts at, by full name (`RunInput.dry`)."""

    base_sha: dict[str, str] = field(default_factory=dict)


def dry_bases(found: FoundTask, dry: DryStart | None) -> dict[str, str]:
    """
    Return each repository's base SHA by full name, as the workspace names it; 422 unless each has a full SHA.

    Empty for a live run (`dry` None).
    """
    if dry is None:
        return {}
    given = {name.lower(): sha for name, sha in dry.base_sha.items()}
    workspace = found.subject or Subject(found.ref, found.config.repositories)
    names = [repo.full_name for repo in workspace.repositories]
    if missing := [name for name in names if not is_sha(given.get(name.lower(), ""))]:
        detail = f"a dry run names a full commit SHA for each repository: none for {', '.join(missing)}"
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, detail)
    return {name: given[name.lower()] for name in names}


def dry_input(spec: RunInput, bases: dict[str, str]) -> RunInput:
    """Return `spec` as a dry run's starting at `bases` (full name -> SHA); unchanged without any (a live run)."""
    if not bases:
        return spec
    repos = [repo.model_copy(update={"base_sha": bases[repo.full_name]}) for repo in spec.repos]
    return spec.model_copy(update={"repos": repos, "dry": True})
