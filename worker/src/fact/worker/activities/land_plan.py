"""
`land_plan`, the landing half of the planning push activities (`PlanPushActivities` extends this class).

`PlanClones` (`fact.worker.activities.plan_clones`) holds the clone and token helpers it uses.

`land_plan` is the first part of a planning session's commit (`LandPlanInput`), as a `shell` step in stage `land`: each
clone commits what it holds, fetches its default branch and merges it into the work branch; a merge conflict pushes
nothing and stays in progress in the clone for the agent (`conflict`). Then each work branch that adds something to its
default branch is pushed (`pushed`), fast-forward only, for the PR that lands it (`fact.worker.activities.plan_pr`:
its files are checked against the planning paths from GitHub's list, never here), and one that adds nothing is deleted
on the remote. The work branch is never rewritten, nothing is forced, and no default branch is ever pushed. Landed
already, the work adds nothing, so committing again after a later failure pushes nothing.

A chat whose work branch also changes its home's `.fact/` (`LandPlanInput.fact_home`) lands its spec from a branch of its
own, built without that folder (`fact.worker.fact_change`); the work branch is pushed and stays, for the PR of the
`.fact/` change (`fact_head`).
"""

from collections.abc import Mapping
from dataclasses import dataclass, field

from fact.core.activity_contract import LAND_PLAN
from fact.core.enums import StepExecutor, StepOutcome
from fact.core.plan_inputs import LandPlanInput, LandPlanResult
from fact.core.tasks import spec_branch
from fact.worker.activities.plan_clones import PlanClones
from fact.worker.activities.push_common import Clone
from fact.worker.fact_change import build_spec, fact_tree
from fact.worker.git_push import push_branch
from fact.worker.large_files import LargeFile, left_out_warning
from fact.worker.plan_land import (
    adds_nothing,
    commit_pending,
    delete_remote_branch,
    fetch_branch,
    fetch_default,
    merge_default,
    stopped_merge,
)
from fact.worker.push_errors import PushRejectedError, PushSecretError, PushTooLargeError
from fact.worker.reporting import StepContext
from temporalio import activity

LAND_STAGE = "land"


@dataclass
class _Landing:
    """One landing's pushes: what each needs, and what they pushed so far (`LandPlanResult`)."""

    token: str | None
    held: Mapping[str, str]
    step: StepContext
    pushed: dict[str, str] = field(default_factory=dict)
    branches: dict[str, str] = field(default_factory=dict)
    fact_head: str | None = None

    def result(self, problem: str | None = None) -> LandPlanResult:
        return LandPlanResult(pushed=self.pushed, branches=self.branches, fact_head=self.fact_head, problem=problem)


class LandPlanActivities(PlanClones):
    """Merges the default branch into each work branch and pushes it for its PR; `PlanPushActivities` subclasses it."""

    @activity.defn(name=LAND_PLAN)
    async def land_plan(self, spec: LandPlanInput) -> LandPlanResult:
        """Merge the default branch into each work branch and push it for its PR (module docstring); records `land`."""
        clones = [c for repo in spec.repos if (c := self._clone(spec, repo)) is not None]
        left_out: dict[str, list[LargeFile]] = {}
        async with (
            self._reporter.step(spec.run_id, LAND_STAGE, StepExecutor.SHELL, spec.attempt) as step,
            self._push_token(spec.run_id, list(spec.handle.repos), step) as token,
        ):
            result = await self._merge_all(clones, token, step, left_out)
            if result.problem is None:
                result = await self._push_work_branches(spec, clones, token, step)
            if result.problem is not None:
                step.log(result.problem)
                step.finish(StepOutcome.FAILED_ERROR, result.problem, outputs=result.model_dump(exclude={"problem"}))
            else:
                heads = ", ".join(f"{result.branches[name]} at {sha[:12]}" for name, sha in result.pushed.items())
                outputs = {"pushed": result.pushed, "branches": result.branches}
                step.finish(StepOutcome.PASSED, f"pushed {heads or 'nothing: the plan adds nothing'}", outputs=outputs)
            for name, files in left_out.items():
                step.warn(left_out_warning(name, files))
        return result

    async def _merge_all(
        self, clones: list[Clone], token: str | None, step: StepContext, left_out: dict[str, list[LargeFile]]
    ) -> LandPlanResult:
        """Commit, fetch and merge the default branch in every clone; the conflicts, before anything is pushed."""
        conflicts: dict[str, list[str]] = {}
        for clone in clones:
            name, default = clone.repo.full_name, clone.repo.default_branch
            step.log(f"## {name}: merging {default}")
            stopped = await stopped_merge(clone.git)
            if stopped is None:
                _, large = await commit_pending(clone.git, step.log)
                if large:
                    left_out[name] = large
                await fetch_default(clone.git, self._runner.remote_url(name), default, token, step.log)
                stopped = await merge_default(clone.git, default, step.log)
            if stopped is not None:
                step.log(f"the merge of {default} stopped on a conflict: nothing pushed")
                conflicts[name] = stopped
        if not conflicts:
            return LandPlanResult()
        listed = "; ".join(f"{name}: {', '.join(files) or 'see git status'}" for name, files in conflicts.items())
        problem = f"the merge of the default branch stopped on a conflict, nothing was pushed: {listed}"
        return LandPlanResult(conflict=conflicts, problem=problem)

    async def _push_work_branches(
        self, spec: LandPlanInput, clones: list[Clone], token: str | None, step: StepContext
    ) -> LandPlanResult:
        """Push each work branch that adds something, fast-forward; delete one that adds nothing."""
        landing = _Landing(token, self._run_held(spec.run_id), step)
        for clone in clones:
            name, default = clone.repo.full_name, clone.repo.default_branch
            branch = spec.handle.branches.get(name, clone.repo.branch)
            try:
                if name == spec.fact_home and await fact_tree(clone.git, default):
                    await self._push_apart(clone, branch, landing)
                elif await adds_nothing(clone.git, default):
                    step.log(f"## {name}: the work adds nothing to {default}")
                    await self._drop(clone, branch, landing)
                else:
                    landing.pushed[name] = await self._push_one(clone, branch, landing)
                    landing.branches[name] = branch
            except PushRejectedError as exc:
                return landing.result(f"{name}: {exc}; the work branch was taken over, nothing was merged")
            except (PushSecretError, PushTooLargeError) as exc:
                return landing.result(f"{name}: {exc}; nothing was merged")
        return landing.result()

    async def _push_apart(self, clone: Clone, branch: str, landing: _Landing) -> None:
        """Push the spec on a branch of its own, without the `.fact/` changes, and the work branch, which keeps them."""
        name, default, url = clone.repo.full_name, clone.repo.default_branch, self._url(clone)
        apart = spec_branch(branch)
        await fetch_branch(clone.git, url, apart, landing.token, landing.step.log)
        if await build_spec(clone.git, apart, default):
            landing.pushed[name] = await self._push_one(clone, apart, landing, built=True)
            landing.branches[name] = apart
        else:
            landing.step.log(f"## {name}: the work changes only .fact/")
            await self._drop(clone, apart, landing)
        landing.fact_head = await self._push_one(clone, branch, landing)

    async def _push_one(self, clone: Clone, branch: str, landing: _Landing, *, built: bool = False) -> str:
        """Push one branch, fast-forward only; return its head. `built`: fact made it in the clone, not checked out."""
        landing.step.log(f"## {clone.repo.full_name}: pushing {branch}")
        return await push_branch(
            clone.git,
            branch,
            url=self._url(clone),
            default_branch=clone.repo.default_branch,
            token=landing.token,
            log=landing.step.log,
            held=landing.held,
            found=landing.step.pushed_secrets.extend,
            built=built,
        )

    async def _drop(self, clone: Clone, branch: str, landing: _Landing) -> None:
        """Delete a branch with nothing to land on the remote, when it is there."""
        name, log = clone.repo.full_name, landing.step.log
        if branch != clone.repo.default_branch and await delete_remote_branch(
            clone.git, branch, url=self._url(clone), token=landing.token, log=log
        ):
            log(f"## {name}: deleted {branch}")

    def _url(self, clone: Clone) -> str:
        return self._runner.remote_url(clone.repo.full_name)
