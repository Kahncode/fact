"""
Dry runs (`docs/spec/21-experiments-and-benchmarks.md`, Dry runs): a run mode, any workflow touching nothing outside it.

A dry run (`RunInput.dry`) starts each repository at its `RepoCheckout.base_sha`, in a clone with no later ref and no
remote; the framework calls no `external` activity (`fact.core.activity_specs.ActivitySpec.external`), the API gives it
no GitHub token and refuses its task writes, and at its end each repository's commits since the base are stored as a
git bundle (`result_key`), named in the run's `result` output (`RESULT_KEY`), which scorers start from.
"""

import re

from fact.core.artifacts import validate_key
from fact.core.types import RepoCheckout, WorkspaceHandle
from pydantic import BaseModel, ConfigDict, Field

RESULT_KEY = "result"  # the dry run's output: its change, ready to open as a PR, and each repository's bundle
READY = "ready"  # the `result` output's state once a `ChangeSet` described the change it did not open
BUNDLES_FIELD = "bundles"  # the `result` output's data: full name -> the bundle's artifact key
BASES_FIELD = "bases"  # the `result` output's data: full name -> the base SHA its bundle applies on
REFUSED_FIELD = "refused"  # the `result` output's data: full name -> the secret found, its bundle never stored
_SHA = re.compile(r"^[0-9a-f]{40}([0-9a-f]{24})?$")


def is_sha(value: str) -> bool:
    """Whether `value` is a full commit SHA (SHA-1 or SHA-256, lowercase hex): a dry run's base is never a ref."""
    return bool(_SHA.fullmatch(value))


def result_key(run_id: str, full_name: str) -> str:
    """Key `runs/<run>/result/<owner>.<repo>.bundle`: one repository's commits since the base, as a git bundle."""
    owner, _, name = full_name.partition("/")
    return validate_key(f"runs/{run_id}/result/{owner}.{name}.bundle".lower())


class StoreResultInput(BaseModel):
    """Bundle each repository's commits since its `base_sha` and store them (`fact.worker.activities.result`)."""

    model_config = ConfigDict(frozen=True)

    run_id: str
    handle: WorkspaceHandle
    repos: list[RepoCheckout]  # the run's, each with its `base_sha`


class StoredResult(BaseModel):
    """
    The bundles stored, full name -> artifact key; a repository with no commit since its base has none.

    `refused`, full name -> what was found: a repository whose commits hold a secret the runner holds, never stored (as
    a live run's push of them is refused, `fact.worker.push_check`).
    """

    model_config = ConfigDict(frozen=True)

    bundles: dict[str, str] = Field(default_factory=dict)
    refused: dict[str, str] = Field(default_factory=dict)
