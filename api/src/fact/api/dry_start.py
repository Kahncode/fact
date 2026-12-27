"""
A dry run's start (`fact.core.dry_run`): `start_task(..., dry=DryStart(base_sha))`, for the factory's own callers.

A dry run names the commit each repository of its workspace starts at (`RepoCheckout.base_sha`), a full SHA, never a
ref: what it measures is the workflow on a fixed start, whatever the default branch did since. Scoring runs
start one (`fact.api.scoring_starts`), naming the scored runs' commits too (`DryStart.results`), and benchmark runs
(`fact.api.benchmark_starts`), from their task's base SHAs, with their point (`BenchmarkStart`).
"""

from dataclasses import dataclass, field, replace

from fact.api.run_start import FoundTask, StartError, run_experiments
from fact.core.benchmarks import Forced
from fact.core.dry_run import is_sha
from fact.core.types import RunInput
from fastapi import HTTPException, status


@dataclass(frozen=True)
class DryStart:
    """A dry run's start: the commit each repository starts at, by full name (`RunInput.dry`)."""

    base_sha: dict[str, str] = field(default_factory=dict)
    # a scoring run's (`fact.api.scoring_starts`): the scored runs' commits each repository's clone holds too, by full
    # name; with it, a repository it names no base for starts at its default branch's head
    results: dict[str, list[str]] | None = None


@dataclass(frozen=True)
class BenchmarkStart:
    """A benchmark run's start (`fact.api.benchmark_starts`): its point, the variant forced, its scorers and comparison."""

    point_id: int
    forced: Forced | None = None
    scorers: tuple[str, ...] = ()
    comparison_id: int | None = None  # the comparison that starts it; None: a fill does


def forcing(found: FoundTask, forced: Forced | None) -> FoundTask:
    """Return the task with `forced`, as a comparison or Run on a task forces it; 409 when undeclared."""
    found = replace(found, forced=forced)
    try:
        run_experiments(found, "")
    except StartError as exc:
        raise HTTPException(exc.status, exc.detail) from exc
    return found


def dry_bases(found: FoundTask, dry: DryStart | None) -> dict[str, str]:
    """
    Return each repository's base SHA by full name, as the workspace names it; 422 unless each has a full SHA.

    Empty for a live run (`dry` None).
    """
    if dry is None:
        return {}
    given = {name.lower(): sha for name, sha in dry.base_sha.items()}
    workspace = found.repositories if found.repositories is not None else found.config.repositories
    names = [repo.full_name for repo in workspace]
    if dry.results is not None:  # a scoring run: a base where a scored run gave one
        return {name: given[name.lower()] for name in names if is_sha(given.get(name.lower(), ""))}
    if missing := [name for name in names if not is_sha(given.get(name.lower(), ""))]:
        detail = f"a dry run names a full commit SHA for each repository: none for {', '.join(missing)}"
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, detail)
    return {name: given[name.lower()] for name in names}


def dry_input(spec: RunInput, bases: dict[str, str], dry: DryStart | None) -> RunInput:
    """Return `spec` as a dry run's starting at `bases` (full name -> SHA); unchanged for a live run (`dry` None)."""
    if dry is None:
        return spec
    results = {name.lower(): shas for name, shas in (dry.results or {}).items()}
    repos = [
        repo.model_copy(
            update={
                "base_sha": bases.get(repo.full_name),
                "results": None if dry.results is None else list(results.get(repo.full_name.lower(), [])),
            }
        )
        for repo in spec.repos
    ]
    return spec.model_copy(update={"repos": repos, "dry": True})
