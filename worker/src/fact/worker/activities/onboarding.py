"""
`seed_home`, the control activity of the factory's `onboard` workflow (`docs/spec/onboarding.md`, The workflow).

It gives an empty home its first commit, a README on its default branch, through the contents API, so the work branch
has a base to open its PR on; a home that has a commit is left as it is. It holds the control worker's GitHub App;
nothing of the repository runs here.
"""

import base64

from fact.core.activity_contract import SEED_HOME
from fact.core.github import GitHubApp, GitHubError, split_full_name
from fact.core.logging import bind_run, get_logger
from fact.core.onboarding import SeedHomeInput
from temporalio import activity
from temporalio.exceptions import ApplicationError

log = get_logger(__name__)

SEED_MESSAGE = "Initial commit"


class OnboardingActivities:
    def __init__(self, github: GitHubApp | None) -> None:
        self._github = github

    def _app(self) -> GitHubApp:
        if self._github is None:
            msg = "this worker has no GitHub App: onboarding reads the home through the control worker's"
            raise ApplicationError(msg, non_retryable=True)
        return self._github

    @activity.defn(name=SEED_HOME)
    async def seed_home(self, spec: SeedHomeInput) -> None:
        with bind_run(spec.run_id):
            app = self._app()
            owner, name = split_full_name(spec.home)
            token = await app.installation_token(spec.home)
            readme = base64.b64encode(f"# {name}\n".encode()).decode()
            body = {"message": SEED_MESSAGE, "content": readme, "branch": spec.default_branch}
            async with app.api_client(token.token) as client:
                try:
                    await client.get(f"/repos/{owner}/{name}/git/ref/heads/{spec.default_branch}")
                except GitHubError:
                    await client.put(f"/repos/{owner}/{name}/contents/README.md", json=body)
                    log.info("home_seeded", home=spec.home, branch=spec.default_branch)
                    return
            log.info("home_seed_skipped", home=spec.home)  # it has a commit, or an earlier attempt made it
