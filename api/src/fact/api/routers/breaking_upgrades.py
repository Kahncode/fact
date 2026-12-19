"""
A breaking upgrade of the hosted factory (`fact.api.breaking_upgrade`, `docs/spec/upgrades.md`, On the hosted factory).

The deploy's routes take its job's GitHub OIDC token alone (`deploy_job()`, `fact.api.auth.deploy_job`):

- `POST /api/v1/upgrade/breaking` (`{factory_sha, reasons}`): prepare an upgrade to that commit. Nothing new starts
  from then on, and every open run is recorded, then asked to stop. A repeat changes nothing but the commit.
- `GET /api/v1/upgrade/breaking`: its state, after moving it on (`advance`: terminating a run past the stop limit, so a
  deploy waiting on the runs terminates them with no control worker). The deploy goes on once `open_runs` is 0.
- `DELETE /api/v1/upgrade/breaking`: withdraw it, the deploy having failed: the tasks start again on this version.

`POST /api/v1/upgrade/breaking/served` (`service`, `{factory_sha}`) is the control worker's, at each check of its cloud
upgrade (`fact.cli.cloud_upgrade`): it serves that version, so an open upgrade to it is carried out; then the upgrade
moves on, which starts the recorded tasks again once it ended (an hour old, it ends by itself).
"""

from typing import Annotated

from fact.api import breaking_upgrade
from fact.api.auth import RUNNER, SERVICE
from fact.api.auth.policy import deploy_job, service
from fact.api.breaking_upgrade import UpgradeStateOut
from fact.api.deps import get_session
from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

router = APIRouter(prefix="/api/v1/upgrade")
Session = Annotated[AsyncSession, Depends(get_session)]
DEPLOY = [RUNNER, deploy_job()]  # a GitHub job's OIDC token is a `runner` credential (`fact.api.auth.authenticator`)
SHA = r"^[0-9a-f]{40}$"


class PrepareIn(BaseModel):
    factory_sha: str = Field(pattern=SHA)  # the commit the deploy puts in place
    reasons: list[str] = Field(min_length=1)  # why the upgrade is breaking (`breaking_between`), one each


class ServedIn(BaseModel):
    factory_sha: str = Field(pattern=SHA)  # the version the control worker serves, through its start


@router.post("/breaking", dependencies=DEPLOY)
async def prepare(body: PrepareIn, request: Request, session: Session) -> UpgradeStateOut:
    """Hold the factory for a breaking upgrade to the commit, and stop every open run to start its task again."""
    api_sha, _ = request.app.state.factory_version
    await breaking_upgrade.prepare(request.app.state, body.factory_sha, api_sha, body.reasons)
    return await breaking_upgrade.state_of(session)


@router.get("/breaking", dependencies=DEPLOY)
async def read(request: Request, session: Session) -> UpgradeStateOut:
    """Move the upgrade on (terminate the runs past the stop limit), then say how far it is."""
    await breaking_upgrade.advance(request.app.state)
    return await breaking_upgrade.state_of(session)


@router.delete("/breaking", dependencies=DEPLOY)
async def withdraw(request: Request, session: Session) -> UpgradeStateOut:
    """Withdraw the open upgrade, the deploy having failed: its tasks start again on this version."""
    await breaking_upgrade.withdraw(request.app.state)
    await breaking_upgrade.advance(request.app.state)
    return await breaking_upgrade.state_of(session)


@router.post("/breaking/served", dependencies=[SERVICE, service()])
async def served(body: ServedIn, request: Request, session: Session) -> UpgradeStateOut:
    """Carry out an open upgrade to the version the control worker serves, then move the upgrade on."""
    await breaking_upgrade.served(request.app.state, body.factory_sha)
    await breaking_upgrade.advance(request.app.state)
    return await breaking_upgrade.state_of(session)
