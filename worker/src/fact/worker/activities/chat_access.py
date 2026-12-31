"""
`place_chat_access`: the token a chat's turn reads fact with, from the API into its workspace.

It writes the curl config file of `fact.core.chat_access`, beside the clones and in none of them, whole at each turn:
the header of the turn's person, or none when the API gives them no token, so no turn finds the token of the person
before. The token is in no input, result or log of the activity.
"""

import httpx
from fact.core.activity_contract import PLACE_CHAT_ACCESS
from fact.core.chat_access import CHAT_ACCESS_DIR, CURL_CONFIG, PlaceChatAccessInput
from fact.core.logging import bind_run, get_logger
from fact.worker.chat_tokens import ChatTokens
from fact.worker.harness_files import write_bytes
from fact.worker.runners import Runner, RunnerError
from fact.worker.step_protocol import root_path
from temporalio import activity
from temporalio.exceptions import ApplicationError

log = get_logger(__name__)

WITHOUT = "# fact gave no token for this turn\n"


class ChatAccessActivities:
    """The access of a chat's turn to fact, written where its workspace is."""

    def __init__(self, runner: Runner, tokens: ChatTokens) -> None:
        self._runner = runner
        self._tokens = tokens

    @activity.defn(name=PLACE_CHAT_ACCESS)
    async def place_chat_access(self, spec: PlaceChatAccessInput) -> None:
        """Write the file (module docstring); a retry writes it again."""
        with bind_run(spec.run_id):
            config = await self._config(spec)
            path = root_path(self._runner, spec.handle, CHAT_ACCESS_DIR, CURL_CONFIG)
            try:
                await write_bytes(self._runner, spec.handle, path, config.encode())
            except RunnerError as exc:
                msg = f"writing the chat's access to fact failed: {exc}"
                raise ApplicationError(msg) from exc  # retried: the runner may be busy

    async def _config(self, spec: PlaceChatAccessInput) -> str:
        if spec.user_id is None:
            return WITHOUT
        try:
            token = await self._tokens.token(spec.run_id, spec.user_id)
        except httpx.HTTPError as exc:  # the turn goes on, and its agent says it has no access
            log.warning("chat_token_not_given", user_id=spec.user_id, error=str(exc))
            return WITHOUT
        return f'header = "Authorization: Bearer {token}"\n'
