"""Find, create and update a branch's pull request through the GitHub REST API, and read whether it can merge."""

import asyncio
from contextlib import suppress
from dataclasses import dataclass
from typing import Any
from urllib.parse import quote

import httpx
from fact.core.github import GitHubNotFoundError
from fact.core.github.pages import GitHubListTooLongError, pages
from temporalio.exceptions import ApplicationError

BODY_MAX_CHARS = 65_536  # GitHub rejects a longer PR body; fact fails the step rather than cut it
PR_BODY_TOO_LONG = "PR_BODY_TOO_LONG"
MERGE_STATE_TRIES = 5
OUT_OF_DATE_STATES = frozenset({"dirty", "behind"})  # refusals a merge of the base branch fixes
REFUSED_STATUSES = frozenset({405, 409, 422})  # a merge: not mergeable or blocked, head SHA moved on, not allowed


@dataclass(frozen=True)
class RepoInfo:
    full_name: str
    default_branch: str
    html_url: str  # web URL of the repository, such as https://github.com/owner/repo


@dataclass(frozen=True)
class PullRequest:
    number: int
    url: str  # web URL
    created: bool  # False when an open PR for the branch was reused


async def repo_info(client: httpx.AsyncClient, full_name: str) -> RepoInfo:
    body = (await client.get(f"/repos/{full_name}")).json()
    return RepoInfo(full_name=full_name, default_branch=body["default_branch"], html_url=body["html_url"])


async def branch_head(client: httpx.AsyncClient, full_name: str, branch: str) -> str:
    """Return the commit `branch` points at on GitHub; `GitHubNotFoundError` when it was never pushed."""
    body = (await client.get(f"/repos/{full_name}/git/ref/heads/{quote(branch, safe='/')}")).json()
    return body["object"]["sha"]


async def find_open_pr(client: httpx.AsyncClient, full_name: str, branch: str, base: str) -> dict[str, Any] | None:
    """Return the open PR from `branch` in this repository (not a fork) into `base`, or None."""
    owner = full_name.partition("/")[0]
    params = {"state": "open", "head": f"{owner}:{branch}", "base": base, "per_page": "1"}
    pulls = (await client.get(f"/repos/{full_name}/pulls", params=params)).json()
    return pulls[0] if pulls else None


def _checked(body: str) -> str:
    """Return `body`, or fail for good when GitHub would refuse it as too long: a PR body is never cut."""
    if len(body) > BODY_MAX_CHARS:
        msg = f"the PR body is {len(body)} characters, over GitHub's limit of {BODY_MAX_CHARS}"
        raise ApplicationError(msg, type=PR_BODY_TOO_LONG, non_retryable=True)
    return body


async def open_or_update_pr(
    client: httpx.AsyncClient,
    repo: RepoInfo,
    *,
    branch: str,
    title: str,
    body: str,
) -> PullRequest:
    """Reuse the branch's open PR and replace its body, or open a new one against the default branch."""
    body = _checked(body)
    existing = await find_open_pr(client, repo.full_name, branch, repo.default_branch)
    if existing is not None:
        number = existing["number"]
        pr = (await client.patch(f"/repos/{repo.full_name}/pulls/{number}", json={"body": body})).json()
        return PullRequest(number=pr["number"], url=pr["html_url"], created=False)
    payload = {"title": title, "head": branch, "base": repo.default_branch, "body": body}
    pr = (await client.post(f"/repos/{repo.full_name}/pulls", json=payload)).json()
    return PullRequest(number=pr["number"], url=pr["html_url"], created=True)


async def update_pr_text(client: httpx.AsyncClient, full_name: str, number: int, title: str, body: str) -> None:
    body = _checked(body)
    await client.patch(f"/repos/{full_name}/pulls/{number}", json={"title": title, "body": body})


async def update_pr_body(client: httpx.AsyncClient, full_name: str, number: int, body: str) -> None:
    body = _checked(body)
    await client.patch(f"/repos/{full_name}/pulls/{number}", json={"body": body})


async def swap_label(client: httpx.AsyncClient, full_name: str, number: int, add: str, remove: str) -> None:
    """Put `add` on the PR and take `remove` off, so it carries exactly one of the two; a missing `remove` is fine."""
    await client.post(f"/repos/{full_name}/issues/{number}/labels", json={"labels": [add]})
    with suppress(GitHubNotFoundError):
        await client.delete(f"/repos/{full_name}/issues/{number}/labels/{quote(remove, safe='')}")


async def merge_state(  # noqa: PLR0913 - the PR, the commit it must be about, and the retry
    client: httpx.AsyncClient,
    full_name: str,
    number: int,
    head_sha: str,
    *,
    tries: int = MERGE_STATE_TRIES,
    delay_s: float = 2.0,
) -> str | None:
    """
    Return the PR's `mergeable_state` (`dirty`: conflicts with its base, `behind`, `clean`, `blocked`, ...) at `head_sha`.

    GitHub computes mergeability in the background after a push and answers `unknown` (`mergeable: null`) meanwhile,
    and right after a push it may still describe the previous head. Both count as not known yet: ask again up to `tries`
    times, then None.
    """
    for i in range(tries):
        body = (await client.get(f"/repos/{full_name}/pulls/{number}")).json()
        if body.get("mergeable") is not None and body.get("head", {}).get("sha") == head_sha:
            return body.get("mergeable_state")
        if i + 1 < tries:
            await asyncio.sleep(delay_s)
    return None


FILES_MAX = 3000  # GitHub lists at most this many files of a PR


@dataclass(frozen=True)
class PRFile:
    """One file of a PR as GitHub lists it: `status` `added`, `removed`, `modified`, `renamed`, ...; `previous`: a rename's old path."""

    path: str
    status: str
    previous: str | None = None

    @property
    def paths(self) -> list[str]:
        """The paths it touches: a rename's two."""
        return [self.path] if self.previous is None else [self.previous, self.path]


class PRFilesError(Exception):
    """GitHub's list of a PR's files is not the whole change (over `FILES_MAX` files): nothing can be judged from it."""


async def pr_files(client: httpx.AsyncClient, full_name: str, number: int) -> list[PRFile]:
    """
    Return every file the PR changes, as GitHub lists them (against the merge base with its base branch), every page.

    A PR with more files than GitHub lists (`FILES_MAX`) raises `PRFilesError`: a check must never pass on part of it.
    """
    path = f"/repos/{full_name}/pulls/{number}/files"
    try:
        # one under: GitHub cuts its list at `FILES_MAX`, so a list that long may not be the whole change
        files = await pages(client, path, most=FILES_MAX - 1)
    except GitHubListTooLongError as exc:
        msg = f"PR #{number} of {full_name} changes more than the {FILES_MAX} files GitHub lists"
        raise PRFilesError(msg) from exc
    return [
        PRFile(path=f["filename"], status=str(f.get("status", "")), previous=f.get("previous_filename")) for f in files
    ]
