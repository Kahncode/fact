"""What a chat's commit knows of its `.fact/` change, and the step that opens its PR (`fact.sdk.planning`)."""

from dataclasses import dataclass

from fact.core.change_set_inputs import PRDescription
from fact.core.proposal import Proposal
from fact.core.types import RepoCheckout
from fact.sdk.commit_error import CommitError

FACT_PR_STEP = ("fact_pr", "Open the .fact/ PR")  # a plan's last step, with a `.fact/` change

NO_FACT_CHANGE = "the default branch already has the `.fact/` change: no PR to open"


@dataclass(frozen=True)
class FactChange:
    """A chat's `.fact/` change at its commit: the home that holds it, and the one its check passed on ("" none)."""

    home: RepoCheckout
    checked: str  # `CheckpointResult.fact_tree`


def fact_pr_text(proposal: Proposal) -> PRDescription:
    """Return the `.fact/` PR's title and description; the session refuses a commit without them."""
    if proposal.fact_pr is None:
        msg = "the proposal has no title and description for the `.fact/` PR (fact_pr)"
        raise CommitError(msg)
    return PRDescription(title=proposal.fact_pr.title, body=proposal.fact_pr.body)
