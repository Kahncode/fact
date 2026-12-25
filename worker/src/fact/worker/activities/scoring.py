"""
A scoring run's activities (`fact.core.scorers`, `fact.sdk.scorers`).

- `read_score_targets` (control): the facts of one run the scoring run scores, `GET /runner/runs/{id}/score-targets`
  with its run token.
- `record_scores` (control): each scored run's scores, `PUT /runs/{scored}/scores` with the scoring run's token (the
  API records it as the scoring run), named with the scorer and its version. Replaces what an earlier attempt wrote.
- `checkout_result` (workspace): each repository of the scoring run's clone put at the scored run's result, detached
  so the task branch stays at the scoring run's base (its own result stays empty): a live run's pushed head, which the
  clone holds (`RepoCheckout.results`, `fact.worker.runners.dry_clone`), its base the merge base with the default
  branch's head; a dry run's bundle, downloaded and fetched on its base; else the scoring run's base. What a scorer
  left in the clone (changes, untracked files) is cleaned first; ignored files (what setup made) stay.
"""

from typing import Any

import httpx
from fact.core.activity_contract import CHECKOUT_RESULT, READ_SCORE_TARGETS, RECORD_SCORES
from fact.core.logging import bind_run, get_logger
from fact.core.scorers import (
    CheckedOut,
    CheckedOutRepo,
    CheckoutResultInput,
    ReadTargetsInput,
    RecordScoresInput,
    ScoreTarget,
    TargetResult,
)
from fact.worker.harness_files import write_bytes
from fact.worker.reporting import StepReporter
from fact.worker.runners import Runner, RunnerError
from fact.worker.workspace_git import WorkspaceGit
from pydantic import TypeAdapter
from temporalio import activity
from temporalio.exceptions import ApplicationError

log = get_logger(__name__)

API_PREFIX = "/api/v1"
SERVER_ERROR = 500
BUNDLE_FILE = "fact-scored.bundle"  # in the clone's git folder, never in its files
SCORED_REF = "refs/fact/scored"
_TARGETS = TypeAdapter(list[ScoreTarget])


class ScoringActivities:
    """The control activities of a scoring run: its targets read, its scores written."""

    def __init__(self, api_base_url: str, http_client: httpx.AsyncClient) -> None:
        self._base = api_base_url.rstrip("/") + API_PREFIX
        self._http = http_client

    @activity.defn(name=READ_SCORE_TARGETS)
    async def read_score_targets(self, spec: ReadTargetsInput) -> list[ScoreTarget]:
        url = httpx.URL(f"{self._base}/runner/runs/{spec.run_id}/score-targets", params={"scored": spec.scored})
        response = await self._send(spec.run_id, "get", str(url), None)
        return _TARGETS.validate_python(response.json())

    @activity.defn(name=RECORD_SCORES)
    async def record_scores(self, spec: RecordScoresInput) -> None:
        for scored, values in spec.scores.items():
            body = [
                {
                    "name": v.name,
                    "value": v.value,
                    "note": v.note,
                    "scorer": spec.scorer,
                    "scorer_version": spec.version,
                }
                for v in values
            ]
            await self._send(spec.run_id, "put", f"{self._base}/runs/{scored}/scores", body)
        with bind_run(spec.run_id):
            log.info("scores_recorded", scorer=spec.scorer, version=spec.version, runs=len(spec.scores))

    async def _send(self, run_id: str, method: str, url: str, body: Any) -> httpx.Response:  # noqa: ANN401 - JSON
        """Send `body`; a 4xx will not get better on retry, anything else is left to the activity's retry policy."""
        try:
            response = await self._http.request(method, url, json=body)
            response.raise_for_status()
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code < SERVER_ERROR:
                msg = f"the API refused scoring run {run_id}: {exc.response.status_code} {exc.response.text}"
                raise ApplicationError(msg, non_retryable=True) from exc
            raise
        return response


class CheckoutActivities:
    """The workspace activity of a scoring run: its clone put at a scored run's result."""

    def __init__(self, runner: Runner, reporter: StepReporter) -> None:
        self._runner = runner
        self._reporter = reporter

    @activity.defn(name=CHECKOUT_RESULT)
    async def checkout_result(self, spec: CheckoutResultInput) -> CheckedOut:
        results = {r.full_name.lower(): r for r in spec.results}
        done = CheckedOut()
        with bind_run(spec.run_id):
            for full_name, worktree in spec.handle.repos.items():
                git = WorkspaceGit(self._runner, spec.handle, worktree)
                branch = spec.handle.branches.get(full_name, "")
                try:
                    repo = await self._checkout(git, branch, results.get(full_name.lower()), done)
                except RunnerError as exc:
                    msg = f"checking out the result of run {spec.target} in {full_name} failed: {exc}"
                    raise ApplicationError(msg) from exc
                done.repos[full_name] = repo.model_copy(update={"path": worktree})
            log.info("result_checked_out", target=spec.target, missing=done.missing)
        return done

    async def _checkout(
        self, git: WorkspaceGit, branch: str, result: TargetResult | None, done: CheckedOut
    ) -> CheckedOutRepo:
        """Put one clone at the result; back at the scoring run's base (its branch) when there is none to reach."""
        await git.lines("reset", "--quiet", "--hard")
        await git.lines("clean", "--quiet", "-fd")
        head, base = await self._head(git, result) if result is not None else (None, None)
        if result is not None and head is None:
            done.missing.append(result.full_name)
        if head is None:
            await git.lines("checkout", "--quiet", "--force", branch)
            return CheckedOutRepo(path="")
        await git.lines("checkout", "--quiet", "--force", "--detach", head)
        if base is None:
            base = await _merge_base(git, head)
        return CheckedOutRepo(path="", head=head, base=base)

    async def _head(self, git: WorkspaceGit, result: TargetResult) -> tuple[str | None, str | None]:
        """Return the result's commit, once the clone holds it, and its base; (None, None) when it cannot."""
        if result.bundle is not None:
            data = await self._reporter.download(result.bundle)
            if data is None or not result.base or not await _has(git, result.base):
                return None, None
            path = f"{await git.value('rev-parse', '--absolute-git-dir')}/{BUNDLE_FILE}"
            await write_bytes(self._runner, git.handle, path, data)
            heads = await git.lines("bundle", "list-heads", path)
            if not heads:
                return None, None
            sha, _, ref = heads[0].partition(" ")
            await git.lines("fetch", "--quiet", "--no-tags", "--no-write-fetch-head", path, f"+{ref}:{SCORED_REF}")
            return sha, result.base
        head = result.head or result.base  # a dry run with no commit since its base: the base is its result
        if head is None or not await _has(git, head):
            return None, None
        return head, result.base


async def _has(git: WorkspaceGit, sha: str) -> bool:
    return await git.ok("cat-file", "-e", f"{sha}^{{commit}}")


async def _merge_base(git: WorkspaceGit, head: str) -> str | None:
    """Return the fork point of `head` from the default branch's head the clone holds (`refs/remotes/origin/*`), if any."""
    refs = await git.lines("for-each-ref", "--format=%(refname)", "refs/remotes/origin/")
    for ref in refs:
        code, lines = await git("merge-base", head, ref)
        if code == 0 and lines and lines[0].strip() != head:
            return lines[0].strip()
    return None
