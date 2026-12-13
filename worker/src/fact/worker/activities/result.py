"""
`store_result`: a dry run's commits since its base, kept as one git bundle per repository (`fact.core.dry_run`).

A dry run pushes nothing (`fact.sdk.dry_runs`), so at its end each repository whose task branch has commits after its
`base_sha` is bundled in its clone (`git bundle create <file> <branch> ^<base>`: the branch's commits since the base,
the base its prerequisite), read back through the runner and uploaded to `runs/<run>/result/<owner>.<repo>.bundle`
through a presigned URL, as every artifact of a runner is. A scorer applies it on the base SHA (`git fetch <bundle>
<branch>`) to get the run's last commit. Idempotent: the keys are the run's.

The bundle is a packfile, compressed and binary: it is stored as it is, not scrubbed (a scrub would corrupt it), and an
artifact can be read by more people than the run's (an anonymous reader of a public project). So before bundling, the
commits since the base go through the push check a live push goes through (`fact.worker.push_check`, over
`<branch> ^<base>`): a secret the runner holds in one refuses the bundle, which is not stored (`StoredResult.refused`);
a betterleaks rule's finding is logged and the bundle stored, as a live push goes on. A check that cannot run stores
nothing: the activity fails and is retried.
"""

import tempfile
from collections.abc import Callable, Mapping
from pathlib import Path

from fact.core.activity_contract import STORE_RESULT
from fact.core.dry_run import StoredResult, StoreResultInput, result_key
from fact.core.logging import bind_run, get_logger
from fact.core.types import RepoCheckout
from fact.worker.harness_files import read_bytes
from fact.worker.push_check import PushCheckError, check_push
from fact.worker.reporting import StepReporter
from fact.worker.runners import Runner, RunnerError
from fact.worker.workspace_git import WorkspaceGit
from temporalio import activity
from temporalio.exceptions import ApplicationError

log = get_logger(__name__)
BUNDLE_FILE = "fact-result.bundle"  # in the clone's git folder, never in its files


class ResultActivities:
    def __init__(self, runner: Runner, reporter: StepReporter, held: Callable[[], Mapping[str, str]]) -> None:
        self._runner = runner
        self._reporter = reporter
        self._held = held  # the secrets the runner holds, which no stored commit may carry

    @activity.defn(name=STORE_RESULT)
    async def store_result(self, spec: StoreResultInput) -> StoredResult:
        """Bundle and upload each repository's commits since its base; return the keys, none for a repository without."""
        bundles: dict[str, str] = {}
        refused: dict[str, str] = {}
        with bind_run(spec.run_id):
            for repo in spec.repos:
                try:
                    data = await self._bundle(spec, repo, refused)
                except (RunnerError, PushCheckError) as exc:
                    msg = f"bundling {repo.full_name} failed: {exc}"
                    raise ApplicationError(msg) from exc  # retried: the runner may be busy
                if data is None:
                    continue
                key = result_key(spec.run_id, repo.full_name)
                with tempfile.TemporaryDirectory(prefix="fact-result-") as folder:
                    path = Path(folder) / BUNDLE_FILE
                    path.write_bytes(data)
                    if not await self._reporter.upload(key, path, scrubbed=True):  # binary: never scrubbed
                        msg = f"uploading the result of {repo.full_name} failed"
                        raise ApplicationError(msg)
                log.info("result_stored", repo=repo.full_name, key=key, size=len(data))
                bundles[repo.full_name] = key
        return StoredResult(bundles=bundles, refused=refused)

    async def _bundle(self, spec: StoreResultInput, repo: RepoCheckout, refused: dict[str, str]) -> bytes | None:
        """
        Return the bundle of the repository's commits since its base; None without a base or any commit since.

        None too when they hold a secret the runner holds: what was found is added to `refused`, never the value.
        """
        worktree = spec.handle.repos.get(repo.full_name)
        if worktree is None or not repo.base_sha:
            return None
        git = WorkspaceGit(self._runner, spec.handle, worktree)
        branch = spec.handle.branches.get(repo.full_name, repo.branch)
        if await git.value("rev-list", "--count", f"{repo.base_sha}..refs/heads/{branch}") == "0":
            return None
        check = await check_push(git, branch, dict(self._held()), [f"refs/heads/{branch}", f"^{repo.base_sha}"])
        for finding in check.rules:
            log.warning("result_secret_rule", repo=repo.full_name, finding=str(finding))
        if check.held:
            refused[repo.full_name] = "; ".join(f"a secret fact holds: {finding}" for finding in check.held)
            log.warning("result_refused", repo=repo.full_name, findings=len(check.held))
            return None
        path = f"{await git.value('rev-parse', '--absolute-git-dir')}/{BUNDLE_FILE}"
        await git.lines("bundle", "create", "--quiet", path, f"refs/heads/{branch}", f"^{repo.base_sha}")
        data = await read_bytes(self._runner, spec.handle, path)
        if data is None:
            msg = f"the bundle of {repo.full_name} was not written"
            raise RunnerError(msg)
        return data
