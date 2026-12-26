"""
The inputs and results of the review activities: the wait for a PR's review, and the conversation steps of `converse`.
"""

from datetime import datetime
from typing import Any, Literal

from fact.core.types import BranchHead, PRRef
from pydantic import BaseModel, ConfigDict, Field

# what `wait_for_review` saw on a PR: a person merged or closed it, pushed a commit the run did not make to it (its
# branch was taken over), approved it, requested changes, or commented; or a CI job that waited for a person to approve
# its deployment has finished (`approval_settled`: approved and run, or rejected), so CI is read again
ReviewEventType = Literal[
    "merged", "closed", "taken_over", "approved", "changes_requested", "commented", "approval_settled"
]
# the events that answer a review request (`prs_ready`): a Comment review's reply-only round still waits for one
ANSWERING_REVIEW_EVENTS: frozenset[str] = frozenset({"approved", "changes_requested", "merged", "closed"})
# a review's own body, an inline comment on the diff (`review_comment`), or a conversation comment (`comment`)
CommentType = Literal["review", "review_comment", "comment"]


class _Input(BaseModel):
    model_config = ConfigDict(frozen=True)


class AwaitedApproval(_Input):
    """CI jobs on a PR's head that waited for a person to approve their deployment when CI was last read."""

    pr: PRRef  # at the head CI was read on
    checks: list[str]  # the check runs' names


class WaitForReviewInput(_Input):
    run_id: str
    prs: list[PRRef]  # the PRs still open; each is polled until something happens on it
    handled_reviews: list[int] = Field(default_factory=list)  # review ids the run acted on: never returned again
    # reviews submitted before this are ignored: on a PR an earlier run opened, earlier runs answered them
    reviews_since: datetime | None = None
    own_heads: list[str] = Field(default_factory=list)  # the run's own commits: a PR head outside them was taken over
    # CI jobs waiting for a deployment approval: one that finished is an `approval_settled` event on its PR
    awaiting_approval: list[AwaitedApproval] = Field(default_factory=list)
    # PRs, at their head, whose approval the run holds until a deployment approval: another approval of one is no event
    held_approvals: list[PRRef] = Field(default_factory=list)


class ReviewEvent(_Input):
    """The first thing that happened on one PR; `pr.head_sha` is the PR's head on GitHub when it was read."""

    pr: PRRef
    review_event_type: ReviewEventType
    review_id: int | None = None  # for `approved`, `changes_requested` and `commented`
    reviewer: str = ""  # the review's author's login
    commit_id: str = ""  # the commit the review was submitted on, which may be older than `pr.head_sha`
    older_approvals: list[int] = Field(default_factory=list)  # earlier unhandled approvals this one supersedes
    # unhandled `COMMENTED` reviews submitted before this approval: it overtakes them, and none starts a round
    overtaken_comments: list[int] = Field(default_factory=list)
    head: BranchHead | None = None  # the PR's head as read, with its author for `taken_over`


class Comment(_Input):
    """A person's comment on a PR or an issue, as `collect_comments` read it."""

    id: int
    comment_type: CommentType
    author: str
    body: str
    created_at: datetime
    url: str = ""
    path: str = ""  # an inline comment's file
    line: int | None = None  # and its line, when GitHub still has one
    review_id: int | None = None  # the review an inline comment belongs to; a review's own id for `review`
    in_reply_to: int | None = None  # the thread's first comment, for an inline reply


class Reply(_Input):
    """What a conversation session answers to one comment."""

    comment_id: int
    body: str


class CollectCommentsInput(_Input):
    run_id: str
    repo: str
    number: int  # a PR's or an issue's
    pull_request: bool = True  # False: an issue, which has only conversation comments
    since: datetime | None = None  # only comments made since; None: all of them
    review_id: int | None = None  # this review's body and inline comments are taken whatever `since` says
    mentioning_app: bool = False  # only comments that mention the GitHub App (`@<slug>`, case-insensitive)


class PostRepliesInput(_Input):
    run_id: str
    repo: str
    number: int
    comments: list[Comment]  # what the session read: says where each reply goes
    replies: list[Reply]
    key: str  # one per conversation, so a retried attempt never posts a reply twice
    # the session step whose replies these are: a secret scrubbed from them is a warning on its outputs
    step_id: str | None = None
    step_outputs: dict[str, Any] = Field(default_factory=dict)


class WaitForAnswerInput(_Input):
    """Wait for maintainers' comments mentioning the App on an issue, made since `since` and not in `handled`."""

    run_id: str
    repo: str
    number: int  # the issue's
    since: datetime  # when the question was asked
    handled: list[int] = Field(default_factory=list)  # comment ids an `answer` session already read


class AppSlugInput(_Input):
    run_id: str


class PostCommentInput(_Input):
    """One comment by the App on a PR or an issue, posted once: a comment carrying `key` already there is not posted."""

    run_id: str
    repo: str
    number: int
    body: str
    key: str


class RequestReviewInput(_Input):
    run_id: str
    pr: PRRef
    reviewers: list[str]  # logins
    # the run's first request on this PR: the assignees this task has now are asked, else `reviewers`, else the
    # repository's owner when that is a user account. None: `reviewers` alone
    task_key: str | None = None
