"""
The PRs in the stored `data` of a run's output: a change set's, or a session action's (`fact.core.action_steps`).

`PUT /runs/{run_id}/outputs/{key}` takes any `data`, so a stored one may be malformed: these readers never raise, and
one run's bad row never stops what reads the rows of many.
"""

from pydantic import BaseModel, ConfigDict, Field, ValidationError


class StoredPR(BaseModel):
    """A PR as an output stores it (`fact.core.types.PRRef`); `url` and `head_sha` may be missing."""

    model_config = ConfigDict(frozen=True)

    repo: str
    number: int
    url: str = ""
    head_sha: str | None = None


class _PRsData(BaseModel):
    prs: list[StoredPR] = Field(default_factory=list)


def change_set_prs(data: object) -> list[StoredPR]:
    """
    Return the PRs an output's `data` lists; [] when any of it is malformed.

    Never the valid part alone: a change set read without one of its PRs could be recorded merged while that one is open.
    """
    try:
        return _PRsData.model_validate(data).prs
    except ValidationError:
        return []


def named_repositories(data: object) -> list[str]:
    """
    Return each repository the `prs` of an output's `data` name, those of malformed entries too.

    For refusing an output that names a repository its run may not touch, which a malformed entry must not get past.
    """
    prs = data.get("prs") if isinstance(data, dict) else None
    return [str(pr["repo"]) for pr in prs if isinstance(pr, dict) and "repo" in pr] if isinstance(prs, list) else []
