"""
A run's output keys, and the change set's output.

The keys a run's outputs are recorded under (`RunOutput.key`, unique within the run) that fact itself reads, and
`change_set_output`, which builds the change set's output from its PRs.
"""

from typing import Any

from fact.core.enums import ChangeSetState, MergeReview, OutputType
from fact.core.types import PRRef, RunOutput

CHANGE_SET_KEY = "change_set"
MERGE_REVIEW_FIELD = "merge_review"  # a merged change set output's data: how it merged (`MergeReview`)
TASKS_KEY = "tasks"  # a planning run's output: what its Applies created (key by ref) and edited
PROPOSAL_KEY = "proposal"  # a planning session's output: its current proposal
DISCARDED = "discarded"  # Discard's stop reason, and the `proposal` output's state once it deleted the draft
# the stop reason of a chat an answer on its task settled (a gate's chat: its gate closed), and its `proposal` output's
# state: the plan is discarded, the conversation stays (`fact.api.chat_answers`, `fact.api.gate_chats`)
ANSWERED = "answered"
ENDED = "ended"  # End chat's, both: the chat had nothing to write, and stays in Chats' History
SETTLED_PROPOSALS = (DISCARDED, ANSWERED, ENDED)  # a `proposal` output's states once its chat is settled uncommitted
SESSION_KEY = "session"  # a stopped planning run's output: the agent session it saved (`SavedSession`)


def change_set_output(prs: list[PRRef], state: ChangeSetState, *, merge_review: MergeReview | None = None) -> RunOutput:
    """
    Return the run's change set as an output: its PRs, at their latest pushed head, and its state.

    A merged change set also says how it merged (`merge_review`, in its data's `MERGE_REVIEW_FIELD`).
    """
    data: dict[str, Any] = {"prs": [pr.model_dump() for pr in prs]}
    if merge_review is not None:
        data[MERGE_REVIEW_FIELD] = merge_review.value
    return RunOutput(
        output_type=OutputType.CHANGE_SET,
        key=CHANGE_SET_KEY,
        state=state,
        url=prs[0].url if prs else None,
        data=data,
    )
