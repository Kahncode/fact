"""The `onboard` workflow's `setup` stage: the repository setup checklist, advice that never stops the run."""

from dataclasses import dataclass, field

from fact.core.activity_contract import REPOSITORY_SETUP
from fact.core.enums import RunOutcome
from fact.core.onboarding import HomeState, RepositorySetupInput, RepositorySetupResult
from fact.core.repository_setup import RepositorySetup, SetupCheck, SetupCheckId, SetupStatus
from fact.core.types import RunInput, RunResult
from standard_env import WORKFLOW_QUEUE
from standard_fakes import FakeActivities
from standard_harness import workers
from standard_inputs import REPO
from temporal_env import terminate_if_running, time_skipping_env
from temporalio import activity
from test_onboard_workflow import REVIEW, Onboard, Onboarding, _asked, _home, _input


def _checklist(full_name: str) -> RepositorySetup:
    """Every check `advice` or `unknown`: the worst the checklist can say."""
    statuses = [SetupStatus.ADVICE, SetupStatus.UNKNOWN]
    checks = [
        SetupCheck(id=c, title=c, status=statuses[i % 2], message="change it", link=f"https://github.com/{full_name}")
        for i, c in enumerate(SetupCheckId)
    ]
    return RepositorySetup(full_name=full_name, checks=checks)


@dataclass
class WithSetup(Onboarding):
    setups: list[RepositorySetupInput] = field(default_factory=list)

    @activity.defn(name=REPOSITORY_SETUP)
    async def repository_setup(self, spec: RepositorySetupInput) -> RepositorySetupResult:
        self.setups.append(spec)
        return RepositorySetupResult(repositories=[_checklist(spec.home)])


def _github_issues() -> RunInput:
    """Return the run input with New project's defaults: the home's GitHub issues are the tasks."""
    return _input().model_copy(update={"onboarding_choices": {}})


async def _run(onboarding: WithSetup) -> RunResult:
    real = [
        onboarding.detect_home,
        onboarding.seed_home,
        onboarding.activate_project,
        onboarding.script_step,
        onboarding.agent_step,
        onboarding.record_gate_opened,
        onboarding.repository_setup,
    ]
    env = await time_skipping_env()
    async with workers(env.client, FakeActivities(gate_decisions=None), Onboard, real=real):
        onboarding.client = env.client
        handle = await env.client.start_workflow(
            Onboard.run, _github_issues(), id="run-onboard", task_queue=WORKFLOW_QUEUE, result_type=RunResult
        )
        try:
            return await handle.result()
        finally:
            await terminate_if_running(handle)


async def test_every_check_advice_or_unknown_still_goes_on_to_review_and_the_pr() -> None:
    onboarding = WithSetup(_home(HomeState.NO_FACT), decisions=REVIEW, review_notes=["again"])

    result = await _run(onboarding)

    assert result.outcome == RunOutcome.SUCCEEDED
    assert _asked(onboarding) == ["review", "review"]
    [setup] = onboarding.setups  # once, not again for each review round
    assert (setup.home, setup.task_repository) == (REPO, REPO)  # the home's issues, New project's default
