"""
fact's own deploy job, by its GitHub OIDC token (`docs/spec/access.md`): it handles a breaking upgrade, nothing else.

It prepares, reads and withdraws one (`fact.api.routers.breaking_upgrades`).

The token is verified as a GitHub runners job's (`fact.core.github.oidc`: GitHub's signature, issuer, fact's audience,
expiry), then accepted only from the repository the factory is deployed from (`upgrade.repository`), for `main`
(`REF`) and in the deploy's GitHub environment (`upgrade.deploy_environment`); any other is 403, as is every other
credential (the policy `deploy_job()`).
"""

from http import HTTPStatus

from fact.core.github.oidc import GitHubJob
from fact.core.settings import Settings
from fastapi import HTTPException

REF = "refs/heads/main"
GITHUB = "https://github.com/"
NOT_A_DEPLOY = "only fact's deploy job prepares a breaking upgrade, with the job's GitHub OIDC token"


def deploy_repository(settings: Settings) -> str:
    """Return `owner/repo` of the repository the factory is deployed from, as GitHub's OIDC claims spell it."""
    url = settings.upgrade.repository.removesuffix("/").removesuffix(".git")
    return url.removeprefix(GITHUB)


def refuse_unless_deploy(settings: Settings, job: GitHubJob | None) -> None:
    """Refuse (403) any credential but the deploy job's token: its repository, `main` and its environment."""
    if job is None:
        raise HTTPException(HTTPStatus.FORBIDDEN, NOT_A_DEPLOY)
    expected = (deploy_repository(settings), REF, settings.upgrade.deploy_environment)
    if (job.repository, job.ref, job.environment) != expected:
        raise HTTPException(HTTPStatus.FORBIDDEN, f"{NOT_A_DEPLOY}: from {expected[0]}, {REF}, {expected[2]}")
