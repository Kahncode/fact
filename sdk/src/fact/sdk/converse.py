"""
`converse`, a library step and a component of the run: answer people's comments on a PR or an issue.

Collect the people's comments since a point (`collect_comments`, a control activity), run a read-only agent session
with a prompt whose schema adds `decision`, `replies` (`{comment_id, body}`) or one `reply` (to the latest comment),
and `instructions`, post the replies it wrote as `fact[bot]` (`post_replies`: in their thread for an inline review comment, a PR or issue comment otherwise)
and return its decision. The session holds no GitHub token: it only reads the workspace; fact posts for it. Threads
are never resolved. A session that does not pass, or whose answer does not parse or names a decision not offered,
posts nothing; replies that cannot be posted are logged, and the decision stands.

Read-only is enforced, not only asked: the session runs under the path limit with no path allowed
(`CheckpointSteps.limit_to((), read_only=True)`, then a checkpoint and `unlimit`, as `Agent(paths=...)` does). A
session that committed anything, or left an uncommitted or untracked file, has every clone reset to its head at the
session's start (`fact.worker.path_limit`), nothing pushed, and ends `failed_error` with `outside_paths`
(`CheckpointSteps.refuse_step`): it posts none of its replies and returns no answer. A session that changed nothing
records no checkpoint step.

`ConverseSteps` uses the run's `input`, `agents.session`, `checkpoints`, `attempts` and `activity`.
"""

from collections.abc import Sequence
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, ValidationError
from temporalio import workflow
from temporalio.exceptions import ActivityError

with workflow.unsafe.imports_passed_through():
    from fact.core.activity_contract import COLLECT_COMMENTS, POST_REPLIES
    from fact.core.enums import StepOutcome
    from fact.core.harness_spec import Harness
    from fact.core.payload_text import cut_text, limit_text
    from fact.core.review_inputs import CollectCommentsInput, Comment, PostRepliesInput, Reply
    from fact.core.types import SUMMARY_MAX_BYTES, StepResult
    from fact.sdk.component import Component
    from fact.sdk.failures import CONTEXT_MAX_BYTES

COMMENT_MAX_CHARS = 4000  # of one comment, in the session's context


class ConverseAnswer(BaseModel):
    """What a conversation session decided, the replies it wrote and its instructions for what comes next."""

    model_config = ConfigDict(frozen=True)

    decision: str
    replies: list[Reply] = Field(default_factory=list)
    reply: str = ""  # one reply, to the latest comment, for a prompt that answers a thread as a whole
    instructions: str = ""

    def to_post(self, comments: Sequence[Comment]) -> list[Reply]:
        """Return the replies to post: `replies`, else `reply` to the latest comment read (none if it read none)."""
        if self.replies or not self.reply.strip() or not comments:
            return list(self.replies)
        return [Reply(comment_id=comments[-1].id, body=self.reply)]


class Conversation(BaseModel):
    """A `converse` step: the session's step, its parsed answer (None if it gave none usable) and what it read."""

    model_config = ConfigDict(frozen=True)

    step: StepResult
    answer: ConverseAnswer | None = None
    comments: list[Comment] = Field(default_factory=list)

    @property
    def decision(self) -> str | None:
        return self.answer.decision if self.answer else None


def _comment_text(comment: Comment) -> str:
    where = f" on `{comment.path}`" + (f" line {comment.line}" if comment.line else "") if comment.path else ""
    thread = f", replying to {comment.in_reply_to}" if comment.in_reply_to else ""
    body = comment.body if len(comment.body) <= COMMENT_MAX_CHARS else comment.body[:COMMENT_MAX_CHARS] + "…"
    head = f"#### Comment {comment.id} ({comment.comment_type}) by @{comment.author}{where}{thread}, {comment.created_at:%Y-%m-%d %H:%M} UTC"
    return f"{head}\n\n{body}"


def comments_text(comments: Sequence[Comment]) -> str:
    """Render the comments, oldest first, each under a heading with its id, comment type, author and place."""
    return "\n\n".join(_comment_text(c) for c in comments) or "No comments."


def parse_conversation(result: StepResult, decisions: Sequence[str]) -> tuple[StepResult, ConverseAnswer | None]:
    """Return the step and its answer; a passed step whose answer does not parse or is not offered is `failed_error`."""
    if result.outcome != StepOutcome.PASSED:
        return result, None
    try:
        keys = ("decision", "replies", "reply", "instructions")
        answer = ConverseAnswer.model_validate({k: result.outputs[k] for k in keys if k in result.outputs})
    except ValidationError as exc:
        problem = f"the session ended without a valid structured answer: {exc.error_count()} errors"
    else:
        if answer.decision in decisions:
            return result, answer
        problem = f"the session decided {answer.decision!r}, not one of {', '.join(decisions)}"
    failed = result.model_copy(
        update={"outcome": StepOutcome.FAILED_ERROR, "summary": limit_text(problem, SUMMARY_MAX_BYTES)}
    )
    return failed, None


class ConverseSteps(Component):
    async def converse(  # noqa: PLR0913 - where to read, from when, and what the session may decide
        self,
        stage_id: str,
        prompt: str,
        *,
        repo: str,
        number: int,
        decisions: Sequence[str],
        pull_request: bool = True,
        since: datetime | None = None,
        review_id: int | None = None,
        mentioning_app: bool = False,
        context: str = "",
        harness: Harness | None = None,
    ) -> Conversation:
        """
        Read the people's comments on PR (or issue) `number` since `since`, answer them in one session, post its replies.

        `context` goes before the comments in the session's `$context`. With `review_id`, that review's body and
        comments are read whatever `since` says. With `mentioning_app`, only the comments that mention the App. `harness`
        is the session's (`fact.sdk.harness`); None, the workflow's.
        """
        run_id = self.run.input.run_id
        spec = CollectCommentsInput(
            run_id=run_id,
            repo=repo,
            number=number,
            pull_request=pull_request,
            since=since,
            review_id=review_id,
            mentioning_app=mentioning_app,
        )
        comments = await self.run.activity(COLLECT_COMMENTS, spec, list[Comment])
        brief = "\n\n".join(p for p in (context, f"## Comments\n\n{comments_text(comments)}") if p)
        step = await self._read_only_session(stage_id, prompt, cut_text(brief, CONTEXT_MAX_BYTES), harness)
        step, answer = parse_conversation(step, decisions)
        if answer is not None and (replies := answer.to_post(comments)):
            key = f"{run_id}:{stage_id}-{self.run.attempts(stage_id)}"
            step_id = step.outputs.get("step_id")
            post = PostRepliesInput(
                run_id=run_id,
                repo=repo,
                number=number,
                comments=comments,
                replies=replies,
                key=key,
                step_id=step_id if isinstance(step_id, str) else None,
                step_outputs={k: v for k, v in step.outputs.items() if k != "step_id"},
            )
            try:
                await self.run.activity(POST_REPLIES, post, int)
            except ActivityError as exc:  # the decision still stands; a person sees the replies are missing
                workflow.logger.warning("%s: posting the replies failed: %s", stage_id, exc.cause or exc)
        return Conversation(step=step, answer=answer, comments=comments)

    async def _read_only_session(self, stage_id: str, prompt: str, context: str, harness: Harness | None) -> StepResult:
        """Run the session under the path limit with no path allowed; one that changed anything is refused."""
        checkpoints = self.run.checkpoints
        outside: dict[str, list[str]] = {}
        await checkpoints.limit_to((), read_only=True)
        try:
            step = await self.run.agents.session(stage_id, prompt, context, pr_text=False, ask=False, harness=harness)
        finally:
            try:
                await checkpoints.checkpoint()
            finally:
                outside = checkpoints.unlimit()
        if outside:
            return await checkpoints.refuse_step(stage_id, step, outside)
        return step
