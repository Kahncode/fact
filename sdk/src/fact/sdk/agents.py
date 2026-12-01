"""
Agent sessions, a component of the run: run a session, resume it when that may help, wait out usage limits.

When to resume is decided in `fact.sdk.sessions`. A session the usage limit refused (`rate_limited`) sleeps on a
durable timer until its `resume_at`, however far away (a full weekly window means days), with the run marked
`waiting`, the `status` query saying `usage limit until <time>` and one `usage_wait` notification per pause; then the
same session is resumed.

The `Agent` step type (`fact.sdk.steps`) runs its sessions here, as do the library steps. `AgentSteps` uses the run's
`input`, `workspace`, `next_attempt`, `human` (steering, notes), `stops.note_agent_step`, `asking.ask_person`, `record`,
`activity` and `pull_requests.remember`.
"""

from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from typing import Any

from temporalio import workflow
from temporalio.exceptions import ActivityError

with workflow.unsafe.imports_passed_through():
    from fact.core.activity_contract import (
        AGENT_STEP,
        RECORD_RUN_WAITING,
        AgentStepInput,
        RunWaitingInput,
    )
    from fact.core.enums import NotificationKind, StepOutcome
    from fact.core.factory_project import is_factory
    from fact.core.gates import GateDecision
    from fact.core.types import StepResult
    from fact.sdk.asking import question_of, resume_context, stopped_by
    from fact.sdk.component import Component
    from fact.sdk.sessions import (
        INTERRUPTED,
        LIMIT_PAUSED,
        MAX_ERROR_RETRIES,
        MAX_LIMIT_PAUSES,
        MAX_RESUMES,
        RESUME_DELAY,
        error_retry_context,
        interrupted_session,
        limit_resume_at,
        limit_session,
        retry_reason,
    )
    from fact.sdk.step_defaults import resolve, timeout_s


@dataclass(frozen=True)
class Turn:
    """An interactive step's turn: the answer schema its `reply` and `output` add, and whether it checkpoints."""

    output_schema: dict[str, Any]
    writes: bool = True
    message_at: datetime | None = None  # when the person's message was taken: the step logs its time to a first answer


@dataclass(frozen=True)
class _Options:
    writes: bool = True
    turn: Turn | None = None
    message: bool = False  # `context` is the person's message to the resumed session
    tools: tuple[str, ...] = ()  # the only tools the session gets (`Agent(tools=...)`); empty: every tool


def _limit_exhausted(result: StepResult) -> StepResult:
    summary = f"the usage limit stopped the session {MAX_LIMIT_PAUSES + 1} times: {result.summary}"
    return result.model_copy(update={"outcome": StepOutcome.NEEDS_HUMAN, "summary": summary})


class AgentSteps(Component):
    async def session(  # noqa: PLR0913 - the session's options, each a keyword
        self,
        stage_id: str,
        prompt: str,
        context: str = "",
        *,
        pr_text: bool = True,
        ask: bool = True,
        writes: bool = True,
        tools: Sequence[str] = (),
    ) -> StepResult:
        """
        Run an agent session on `.fact/prompts/<prompt>.md` and return its last step's result: branch on its outcome.

        The session is resumed once (a new attempt of the stage) if the worker stopped during it, or if the agent
        answered `blocked` with `retryable: true`; a step ending `failed_error` is tried once more, its session resumed
        when it has one; see `fact.sdk.sessions`. A session the usage limit refused waits
        for the reset and is resumed, up to `MAX_LIMIT_PAUSES` times, then ends `needs_human`. With `ask`, a session
        answering `blocked` with a `question` (else its `blocker`) asks a person on the task (`fact.sdk.asking`) and is resumed with the
        answer, as many times as it asks; one the person stops stays `needs_human`. Nothing else is retried. With
        `pr_text`, a passed session's `title` and `summary` replace earlier ones for the PR (off for a review: it
        changes nothing); its `assumptions` and `spec_ambiguous` are always kept. Instructions queued by the `steer`
        signal go at the end of the next session's context, then are cleared. Without `writes`, a session that moved a
        branch head gets a warning on its step. With `tools`, the session gets those tools only.
        """
        options = _Options(writes=writes, tools=tuple(tools))
        result = await self._resumed(stage_id, prompt, context, None, options)
        while ask and (question := question_of(result)) is not None:
            answered = await self.run.asking.ask_person(stage_id, question, result.session_id)
            if answered.answer.decision != GateDecision.APPROVE:
                result = stopped_by(result, question, answered)
                break
            reply = resume_context(question, answered)
            session = result.session_id
            again = reply if session else f"{context}\n\n{reply}"  # no session to resume: start it over, answered
            result = await self._resumed(stage_id, prompt, again, session, options)
        if result.outcome == StepOutcome.PASSED:
            self.run.pull_requests.remember(result, pr_text=pr_text)
        return result

    async def turn(self, stage_id: str, prompt: str, message: str, resume: str | None, turn: Turn) -> StepResult:
        """
        One turn of an interactive step (`fact.sdk.interactive`): resume session `resume` with the person's `message`.

        Without a session to resume, the prompt starts one, `message` its context (the opening turn). The turn is
        resumed and retried as any session is (`_resumed`), but never asks a person: one is already there.
        """
        options = _Options(writes=turn.writes, turn=turn, message=resume is not None)
        return await self._resumed(stage_id, prompt, message, resume, options)

    async def _resumed(
        self, stage_id: str, prompt: str, context: str, resume: str | None, options: _Options
    ) -> StepResult:
        """
        Run (or resume) a session, resuming it as `fact.sdk.sessions` says; return its last step's result.

        A person's `message` is sent once; the resumes that follow use the resume prompt, but a usage pause sends it again.
        """
        first_context = context
        resumes = pauses = errors = 0
        while True:
            try:
                result = await self._agent_session(stage_id, prompt, context, resume, options)
            except ActivityError as exc:
                resume = interrupted_session(exc)
                if resume is None or resumes == MAX_RESUMES:
                    raise
                resumes += 1
                workflow.logger.warning("%s: worker stopped during the session; resuming %s", stage_id, resume)
                context, options = INTERRUPTED, replace(options, message=False)
                continue
            if result.outcome == StepOutcome.RATE_LIMITED:
                if pauses == MAX_LIMIT_PAUSES:
                    return _limit_exhausted(result)
                pauses += 1
                limited = await self.wait_out_limit(stage_id, result)
                if options.message:  # never answered: the message goes again to the session it was for
                    resume = limited or resume
                else:
                    resume, context = limited, LIMIT_PAUSED if limited else first_context  # no session: start over
                continue
            retry = error_retry_context(result)
            if retry is not None and errors < MAX_ERROR_RETRIES:
                errors += 1
                workflow.logger.warning("%s: step ended failed_error; trying once more", stage_id)
                resume, options = result.session_id, replace(options, message=False)
                context = retry if resume else f"{first_context}\n\n{retry}"  # no session to resume: start it over
                continue
            reason = retry_reason(result)
            if reason is None or resumes == MAX_RESUMES:
                return result
            resumes += 1
            workflow.logger.info("%s: agent reported a temporary problem; resuming after %s", stage_id, RESUME_DELAY)
            await workflow.sleep(RESUME_DELAY)
            resume, context = result.session_id, f"you reported a temporary problem: {reason}"
            options = replace(options, message=False)

    async def wait_out_limit(self, stage_id: str, result: StepResult) -> str | None:
        """Sleep until a `rate_limited` step's `resume_at`, the run marked waiting and notified; return its session."""
        resume_at = limit_resume_at(result, workflow.now()).astimezone(UTC)
        reason = f"usage limit until {resume_at:%Y-%m-%d %H:%M} UTC"
        workflow.logger.info("%s: %s", stage_id, reason)
        self.run.human.note_waiting(reason)
        run_id = self.run.input.run_id
        await self.run.record(RECORD_RUN_WAITING, RunWaitingInput(run_id=run_id, waiting=True, reason=reason))
        title = f"{self.run.input.task.key}: waiting for Claude usage limit until {resume_at:%Y-%m-%d %H:%M} UTC"
        try:
            await self.run.human.notify(NotificationKind.USAGE_WAIT, title, key=f"usage_wait:{resume_at:%Y%m%dT%H%M}")
            self.run.raise_if_stopped()  # a stop that cancelled the record above is not delivered again
            # a long wait: the session's file is saved, and the resumed session asks for a slot and a fresh workspace
            await self.run.long_waits.enter(stage_id, limit_session(result))
            await workflow.sleep(max(resume_at - workflow.now(), timedelta(0)))
        finally:
            self.run.human.note_waiting(None)
        await self.run.record(RECORD_RUN_WAITING, RunWaitingInput(run_id=run_id, waiting=False, reason=reason))
        return limit_session(result)

    async def _agent_session(
        self, stage_id: str, prompt: str, context: str, resume: str | None, options: _Options
    ) -> StepResult:
        run = self.run.input
        handle = await self.run.workspace()
        limits = resolve(run.step_defaults).agent
        spec = AgentStepInput(
            run_id=run.run_id,
            stage_id=stage_id,
            attempt=self.run.next_attempt(stage_id),
            handle=handle,
            task=run.task,
            prompt_name=prompt.removesuffix(".md"),
            context=self.run.human.with_steering(context),
            defaults=run.defaults,
            stages=run.stages,
            max_turns=limits.max_turns,
            permission_mode=limits.permission_mode,
            home_repo=run.home_repo,
            resume_session_id=resume,
            handoff_ref=run.handoff_ref,
            writes=options.writes,
            message=options.message,
            output_schema=options.turn.output_schema if options.turn else None,
            message_at=options.turn.message_at if options.turn and options.message else None,
            allowed_tools=list(options.tools),
            factory_prompts=is_factory(run.project),
        )
        duration = timedelta(seconds=timeout_s(limits))
        result = await self.run.activity(AGENT_STEP, spec, StepResult, max_duration=duration)
        self.run.human.note_outcome(stage_id, spec.attempt, result.outcome)
        self.run.stops.note_agent_step(stage_id, spec.attempt, result)
        return result
