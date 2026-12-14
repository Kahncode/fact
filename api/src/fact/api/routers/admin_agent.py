"""The local factory admin's choice of agent for new runs."""

from typing import Annotated

from fact.api import audit
from fact.api.auth import USER
from fact.api.auth.policy import factory_admin
from fact.api.deps import get_session
from fact.core.agent_selection import COMMON_OPTIONS, AgentOption, AgentSelection, read_selection, save_selection
from fact.core.settings import Settings
from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

router = APIRouter(prefix="/api/v1/admin", dependencies=[USER, factory_admin()])
Session = Annotated[AsyncSession, Depends(get_session)]


class AgentSelectionOut(AgentSelection):
    editable: bool
    options: list[AgentOption]


def _options(settings: Settings) -> list[AgentOption]:
    return [
        *COMMON_OPTIONS,
        *(
            AgentOption(provider=key, label=profile.label, default_model=profile.harnesses.default.model)
            for key, profile in sorted(settings.agent_profiles.items())
        ),
    ]


@router.get("/agent")
async def read_agent(request: Request) -> AgentSelectionOut:
    """Return the factory's selection. Runner credentials are never included."""
    settings = request.app.state.settings
    editable = settings.is_dev_environment()
    options = _options(settings) if editable else [COMMON_OPTIONS[0]]
    choice = read_selection(settings.data_dir) if editable else AgentSelection()
    if not any(option.provider == choice.provider for option in options):
        choice = AgentSelection()
    return AgentSelectionOut(**choice.model_dump(), editable=editable, options=options)


@router.put("/agent")
async def select_agent(body: AgentSelection, request: Request, session: Session) -> AgentSelectionOut:
    """Select the adapter and model for future runs."""
    settings = request.app.state.settings
    if not settings.is_dev_environment():
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Agent selection in the panel is available on local factories")
    options = _options(settings)
    option = next((option for option in options if option.provider == body.provider), None)
    if option is None or (body.model is not None and not option.editable_model):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Choose an available agent and model")
    save_selection(settings.data_dir, body)
    await audit.record(session, request, "agent.select", "factory", detail=body.model_dump())
    await session.commit()
    return AgentSelectionOut(**body.model_dump(), editable=True, options=options)
