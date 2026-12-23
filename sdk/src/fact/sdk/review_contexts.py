"""
What a review round's sessions read (`fact.sdk.review_wait`).

The `review_reply` session's context and decisions, and the `$context` of the implement session its `implement`
decision starts (`rework_context`).
"""

from temporalio import workflow

with workflow.unsafe.imports_passed_through():
    from fact.core.payload_text import cut_text
    from fact.core.review_inputs import ReviewEvent
    from fact.sdk.converse import Conversation, comments_text
    from fact.sdk.failures import CONTEXT_MAX_BYTES

REVIEW_DECISIONS = ("implement", "reply")
COMMENT_DECISIONS = ("reply",)  # a Comment review's round only answers: it never changes the code


def reply_decisions(event: ReviewEvent) -> tuple[str, ...]:
    """Return what the `review_reply` session may decide: only `reply` for a Comment review."""
    return COMMENT_DECISIONS if event.review_event_type == "commented" else REVIEW_DECISIONS


def reply_context(event: ReviewEvent) -> str:
    """Return the `review_reply` session's context: which review it answers, before its comments."""
    pr = event.pr
    if event.review_event_type == "commented":
        return (
            f"## The review\n\nReview {event.review_id} by @{event.reviewer} is a Comment review on {pr.url} "
            f"(head `{pr.head_sha}`): it neither approves nor requests changes. Answer it: your replies change "
            "nothing, and your only decision is `reply`. Its comments, and every comment on the PR since fact last "
            "pushed or replied, are below."
        )
    return (
        f"## The review\n\nReview {event.review_id} by @{event.reviewer} requested changes on {pr.url} "
        f"(head `{pr.head_sha}`). Its comments, and every comment on the PR since fact last pushed, are below."
    )


def rework_context(event: ReviewEvent, conversation: Conversation) -> str:
    """Build the `$context` of the implement session a review round's `implement` decision starts."""
    instructions = conversation.answer.instructions if conversation.answer else ""
    intro = (
        f"## Review round\n\n@{event.reviewer} requested changes on {event.pr.url}. The change is already on the "
        "branch and in the open PR: change it as asked, on top of what is there, and commit."
    )
    parts = [
        intro,
        f"### What to change\n\n{instructions or 'See the review comments below.'}",
        f"### Review comments\n\n{comments_text(conversation.comments)}",
    ]
    return cut_text("\n\n".join(parts), CONTEXT_MAX_BYTES)
