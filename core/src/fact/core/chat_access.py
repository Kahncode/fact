"""
How a chat's agent reads its project in fact (`docs/spec/chat-access.md`): where its token is in the workspace.

`place_chat_access` writes `CURL_CONFIG`, a curl config file with the authorization header, before each turn, beside
the clones and in none of them. Its input names the person, never the token: the value goes from the API to the worker
and into that file, never through Temporal.
"""

from fact.core.types import WorkspaceHandle
from pydantic import BaseModel, ConfigDict

CHAT_ACCESS_DIR = "fact-api"  # beside the clones in the workspace, outside every repository
CURL_CONFIG = "curl.conf"  # what `curl --config` reads


class PlaceChatAccessInput(BaseModel):
    """The person whose message the turn answers (`users.id`), whose token replaces the one before; None: nobody's."""

    model_config = ConfigDict(frozen=True)

    run_id: str
    handle: WorkspaceHandle
    user_id: int | None = None
