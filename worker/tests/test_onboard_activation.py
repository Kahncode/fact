"""The `onboard` workflow's `activate`: a project listing a repository its admins do not administer stays onboarding."""

from dataclasses import dataclass

from fact.core.activity_contract import ACTIVATE_PROJECT
from fact.core.enums import OutputType, RunOutcome
from fact.core.onboarding import Activated, ActivateProjectInput, HomeState
from temporalio import activity
from test_onboard_workflow import APPROVE, Onboarding, _home, _run

REFUSED = "widget cannot be activated: none of widget's admins is admin on acme/lib on GitHub"


@dataclass
class Refusing(Onboarding):
    @activity.defn(name=ACTIVATE_PROJECT)
    async def activate_project(self, spec: ActivateProjectInput) -> Activated:
        self.calls.append((ACTIVATE_PROJECT, spec))
        return Activated(project=spec.project, status="onboarding", refused=REFUSED)


async def test_a_refused_activation_ends_the_run_needs_human_saying_why() -> None:
    onboarding = Refusing(_home(HomeState.FACT), diff="", decisions={"review": APPROVE})

    result, _ = await _run(onboarding)

    assert (result.outcome, result.summary) == (RunOutcome.NEEDS_HUMAN, REFUSED)
    assert len(onboarding.of(ACTIVATE_PROJECT)) == 1
    assert OutputType.PROJECT not in {o.output_type for o in result.outputs}  # no project output: not activated
