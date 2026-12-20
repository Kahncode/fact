"""
A chat's session prepared while the person types (`docs/spec/planning-sessions.md`, Starting).

The first keystroke in a new chat, or in a draft's, asks the API (`POST /projects/{project}/chat/prepare`) to prepare
the session its first message would start: the pool's shared container, the session folder with its clones and the
agent's process. The API reserves the run id that message's run will take, keeps one row per person and project
(`fact.core.prepared_session_models.PreparedSession`, which the first message takes within `PREPARED_TTL`) and starts the framework workflow
`fact.prepare_session` (`PREPARE_WORKFLOW`) on the project's workflow queue, served by each version's workflow worker
(`fact.worker.prepare_workflow`). It prepares the run's workspace on a runner of the pool with no slot (`PREPARE_CHAT`),
restores a draft's saved agent session, starts the agent (`PREPARE_AGENT`, `fact.core.harness_protocol.HarnessRequest
.prepare`), then, `PREPARED_TTL` plus `DISCARD_MARGIN` later, removes it unless a run holds it on that machine
(`DISCARD_PREPARED`). The run of the first message has the reserved id, so its `prepare_workspace` finds the folder
finished, as a retry would; a new chat's clones are on `PREPARED_BRANCH` until then, renamed to the task's branch.

Nothing of it lives in a process's memory: the row in the database, the workflow in Temporal, the folder on the runner's
disk (whose start removes it, as any session folder of no run).
"""

from datetime import timedelta

from fact.core.types import RunInput
from pydantic import BaseModel, ConfigDict

PREPARE_WORKFLOW = "fact.prepare_session"  # the framework workflow every project's workflow worker serves
PREPARED_TTL = timedelta(minutes=5)  # a prepared session no first message took by then is removed
# after the TTL, before the removal: a first message that took the session just in time has its run's slot claimed
DISCARD_MARGIN = timedelta(minutes=1)
PREPARE_TIMEOUT = timedelta(minutes=30)  # the workflow's own: a prepare no runner took ends with nothing to remove
PREPARED_BRANCH = "fact-prepared"  # a new chat's clones' branch, until its first message names its task's
PREPARED_STAGE = "prepared"  # the harness folder of the agent's start, beside the turns' own


def prepare_workflow_id(run_id: str) -> str:
    return f"prepare-{run_id}"


class PrepareInput(BaseModel):
    """
    What `fact.prepare_session` prepares: `run`, the input of the run the first message would start, with its reserved id.

    `workflow` is that run's workflow, by its registered name; a new chat's `run.task` is a placeholder and its repos are
    on `PREPARED_BRANCH`.
    """

    model_config = ConfigDict(frozen=True)

    run: RunInput
    workflow: str
