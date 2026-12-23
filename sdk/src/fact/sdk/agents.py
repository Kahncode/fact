"""
Agent sessions, a component of the run: run a session and resume it when that may help.

When to resume is decided in `fact.sdk.sessions`. A session the account's usage limit refused is no failure: the run
waits for the reset and resumes the same session (`fact.sdk.pool_holds`), as many times as it is refused. Before each
session, a paused pool holds the run (`PoolHoldSteps.before_step`).

The `Agent` step type (`fact.sdk.steps`) runs its sessions here, as do the library steps. `AgentSteps` uses the run's
`input`, `workspace`, `next_attempt`, `human` (steering: `take_steering`, `while_running`, `delivered_while_running`; notes), `stops.note_agent_step`, `asking.ask_person`, `base_sync.base_merges`, `record`,
`activity` and `pull_requests.remember`.
"""

from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from typing import Any

from temporalio import workflow
from temporalio.exceptions import ActivityError

with workflow.unsafe.imports_passed_through():
    from fact.core.activity_contract import AGENT_STEP, RECORD_STEP_INSTRUCTIONS
    from fact.core.enums import HumanNeed, StepOutcome
    from fact.core.factory_project import is_factory
    from fact.core.gates import GateDecision
    from fact.core.harness_spec import LIVE_SESSION, RESUME, STEER, Harness
    from fact.core.step_inputs import AgentStepInput, StepInstructionsInput
    from fact.core.types import StepResult
    from fact.sdk.asking import need_of, resume_context, stopped_by, superseded
    from fact.sdk.component import Component
    from fact.sdk.pool_holds import LIMIT_RESUMED, limit_refused
    from fact.sdk.run_instructions import received, with_run_instructions
    from fact.sdk.sessions import (
        INTERRUPTED,
        MAX_ERROR_RETRIES,
        MAX_RESUMES,
        RESUME_DELAY,
        HandBack,
        error_retry_context,
        handed_back,
        interrupted_session,
        retry_reason,
    )
    from fact.sdk.steering import steering_context
    from fact.sdk.step_defaults import resolve, timeout_s


NOTHING_TO_DO = "nothing_to_do"  # an answer's `status` when nothing in the repositories needs changing


@dataclass(frozen=True)
class Turn:
    """An interactive step's turn: the answer schema its `reply` and `output` add, and whether it checkpoints."""

    output_schema: dict[str, Any]
    writes: bool = True
    message_at: datetime | None = None  # when the person's message was taken: the turn is timed from it


@dataclass(frozen=True)
class _Options:
    writes: bool = True
    turn: Turn | None = None
    message: bool = False  # `context` is the person's message to the resumed session
    harness: Harness | None = None  # the step's own (`Agent(harness=...)`); None: its workflow's, else the SDK's
    set_up: bool = True  # False: the checkout without the repositories' setup (`Run.checkout`)
    hand_back: HandBack | None = None  # takes a blocked result back before it is resumed or asked (`fact.sdk.sessions`)
    instructions: str | None = None  # an interactive turn's step context, as the harness's instructions on every turn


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
        harness: Harness | None = None,
        set_up: bool = True,
        supersede_on_base_merge: bool = False,
        hand_back: HandBack | None = None,
    ) -> StepResult:
        """
        Run an agent session on `.fact/prompts/<prompt>.md` and return its last step's result: branch on its outcome.

        The session is resumed once (a new attempt of the stage) if the worker stopped during it, or if the agent
        answered `blocked` with `retryable: true`; a step ending `failed_error` is tried once more, its session resumed
        when it has one; see `fact.sdk.sessions`. A session the usage limit refused waits for the reset and is resumed,
        counting toward neither (`fact.sdk.pool_holds`). With `ask`, a session
        answering `blocked` with a `human_need` (an action to take, or a `question`; else its `blocker`) asks a person on
        the task (`fact.sdk.asking`) and is resumed with the answer, as many times as it asks; one the person stops stays
        `needs_human`. A passed session answering `nothing_to_do`, or one resumed after a person did what it asked,
        gives the run its `nothing_to_do` summary: a run that ends with no change ends `nothing_to_do` with it, and
        closes its task (`fact.sdk.lifecycle`). Nothing else is retried. With
        `pr_text`, a passed session's `title` and `summary` replace earlier ones for the PR (off for a review: it
        changes nothing); its `assumptions` and `spec_ambiguous` are always kept. The run's instructions
        (`RunInput.instructions`) go into every new session's context (`fact.sdk.run_instructions`); a person's instruction
        (Add instruction, the `instruct` signal) reaches the running session when its harness declares `steer`
        (`HumanSteps.while_running`), else it goes at the end of the next session's context. Without `writes`, a session that moved a
        branch head gets a warning on its step. `harness` is the step's own (`fact.sdk.harness`); None, its workflow's,
        else the SDK's default (`Run.harness`). A harness without `resume` never resumes: a retry starts the session
        over with its first context. Without `set_up`, the session runs in the run's checkout without the repositories'
        `setup` (`Run.checkout`): a framework session that reads only its context and the prompts.

        Once a person approved, the workspace is prepared before the resume (`Run.workspace`, which takes the base
        into a resumed branch the base moved past). With `supersede_on_base_merge` (a CI fix: its question is about a
        result on the old head), a base merged into the branch since the question ends the session instead: it is not
        resumed, its result is `superseded` (passed, `outputs.superseded`), and the person's note is queued for the
        next session (`HumanSteps.steer`). Without it, the answer still applies to the work: the session resumes.

        `hand_back` sees each blocked result first (`fact.sdk.sessions.HandBack`): one it takes back is returned at once,
        neither resumed nor asked about (a CI fix's temporary cause, `fact.sdk.ci_reruns`).
        """
        options = _Options(writes=writes, harness=harness, set_up=set_up, hand_back=hand_back)
        result = await self._resumed(stage_id, prompt, context, None, options)
        acted = False  # a person did what the session asked (an action gate's Done)
        while ask and not handed_back(result) and (need := need_of(result)) is not None:
            merges = self.run.base_sync.base_merges  # an `answer` session's workspace may take the base too
            answered = await self.run.asking.ask_person(stage_id, need, result.session_id)
            if answered.answer.decision != GateDecision.APPROVE:
                result = stopped_by(result, need, answered)
                break
            acted = acted or need.human_need == HumanNeed.ACTION
            await (self.run.workspace() if set_up else self.run.checkout())
            if supersede_on_base_merge and self.run.base_sync.base_merges > merges:
                workflow.logger.info("%s: the branch took the base since the question; not resuming", stage_id)
                self.run.human.steer(answered.answer.note)  # an empty note queues nothing
                return superseded(need)
            reply = resume_context(need, answered)
            session = result.session_id if self.run.harness(harness).can(RESUME) else None
            again = reply if session else f"{context}\n\n{reply}"  # no session to resume: start it over, answered
            result = await self._resumed(stage_id, prompt, again, session, options)
        if result.outcome == StepOutcome.PASSED:
            self.run.pull_requests.remember(result, pr_text=pr_text)
            if result.outputs.get("status") == NOTHING_TO_DO or acted:  # a run that changes nothing ends with this
                self.run.nothing_to_do = result.summary
        return result

    async def turn(  # noqa: PLR0913 - the turn's parts
        self,
        stage_id: str,
        prompt: str,
        message: str,
        resume: str | None,
        turn: Turn,
        *,
        harness: Harness | None = None,
        instructions: str | None = None,
    ) -> StepResult:
        """
        One turn of an interactive step (`fact.sdk.interactive`): resume session `resume` with the person's `message`.

        Without a session to resume, the prompt starts one, `message` its context (the opening turn). With
        `instructions` (a harness declaring them), the prompt rendered on them, and the run's instructions, is the
        session's instructions on every turn, and `message` the whole prompt. The turn is resumed and retried as any
        session is (`_resumed`), but never asks a person: one is already there.
        """
        as_is = resume is not None or instructions is not None  # `message` is the prompt as it is
        options = _Options(writes=turn.writes, turn=turn, message=as_is, harness=harness, instructions=instructions)
        return await self._resumed(stage_id, prompt, message, resume, options)

    async def _resumed(
        self, stage_id: str, prompt: str, context: str, resume: str | None, options: _Options
    ) -> StepResult:
        """
        Run (or resume) a session, resuming it as `fact.sdk.sessions` says; return its last step's result.

        A person's `message` is sent once; the resumes that follow use the resume prompt.
        """
        first_context = context
        resumes = errors = 0
        can_resume = self.run.harness(options.harness).can(RESUME)
        while True:
            try:
                result = await self._agent_session(stage_id, prompt, context, resume, options)
            except ActivityError as exc:
                resume = interrupted_session(exc) if can_resume else None
                if resume is None or resumes == MAX_RESUMES:
                    raise
                resumes += 1
                workflow.logger.warning("%s: worker stopped during the session; resuming %s", stage_id, resume)
                context, options = INTERRUPTED, replace(options, message=False)
                continue
            if limit_refused(result):  # no failure: it waits for the reset, then the same session goes on
                resume = result.session_id if can_resume else None
                await self.run.pool_holds.wait_for_reset(stage_id, result, resume)
                again = resume is not None and options.message  # a person's message, maybe never read: sent again
                context = context if again else LIMIT_RESUMED if resume else first_context
                options = replace(options, message=again)
                continue
            retry = error_retry_context(result)
            if retry is not None and errors < MAX_ERROR_RETRIES:
                errors += 1
                workflow.logger.warning("%s: step ended failed_error; trying once more", stage_id)
                resume, options = result.session_id if can_resume else None, replace(options, message=False)
                context = retry if resume else f"{first_context}\n\n{retry}"  # no session to resume: start it over
                continue
            if options.hand_back is not None and result.outcome == StepOutcome.NEEDS_HUMAN:
                taken = await options.hand_back(result)
                if taken is not None:  # its caller's now: not resumed after a delay
                    return taken
            reason = retry_reason(result)
            if reason is None or resumes == MAX_RESUMES:
                return result
            resumes += 1
            workflow.logger.info("%s: agent reported a temporary problem; resuming after %s", stage_id, RESUME_DELAY)
            await workflow.sleep(RESUME_DELAY)
            resume, context = result.session_id if can_resume else None, f"you reported a temporary problem: {reason}"
            if resume is None:  # no session to resume: start it over
                context = f"{first_context}\n\n{context}"
            options = replace(options, message=False)

    async def _agent_session(
        self, stage_id: str, prompt: str, context: str, resume: str | None, options: _Options
    ) -> StepResult:
        run = self.run.input
        await self.run.pool_holds.before_step(stage_id, resume)  # a paused pool holds the run here
        handle = await self.run.workspace() if options.set_up else await self.run.checkout()
        limits = resolve(run.step_defaults).agent
        harness = self.run.harness(options.harness)
        # an interactive turn keeps its agent alive for the step's idle window, where the harness can
        live = options.turn is not None and harness.can(LIVE_SESSION)
        # any other session takes a person's instructions while it runs, where the harness can
        steering = options.turn is None and harness.can(STEER)
        attempt = self.run.next_attempt(stage_id)
        own = (
            context if resume or options.instructions is not None else with_run_instructions(context, run.instructions)
        )
        rules = None if options.instructions is None else with_run_instructions(options.instructions, run.instructions)
        steered = await self.run.human.take_steering(stage_id, attempt)
        spec = AgentStepInput(
            run_id=run.run_id,
            stage_id=stage_id,
            attempt=attempt,
            handle=handle,
            task=run.task,
            prompt_name=prompt.removesuffix(".md"),
            context=steering_context(own, steered),
            harness=harness,
            max_turns=limits.max_turns,
            permission_mode=limits.permission_mode,
            home_repo=run.home_repo,
            resume_session_id=resume,
            handoff_ref=run.handoff_ref,
            writes=options.writes,
            message=options.message,
            output_schema=options.turn.output_schema if options.turn else None,
            message_at=options.turn.message_at if options.turn else None,
            factory_prompts=run.built_in or is_factory(run.project),
            keep_alive_s=run.idle_stop.total_seconds() if live else None,
            steering=steering,
            instructions=[*([] if resume else received(run.instructions)), *steered],
            instructions_context=rules,
        )
        duration = timedelta(seconds=timeout_s(limits))
        call = self.run.activity(AGENT_STEP, spec, StepResult, max_duration=duration)
        result = await (self.run.human.while_running(spec, call, duration) if steering else call)
        await self._record_instructions(spec, result)
        self.run.human.note_outcome(stage_id, spec.attempt, result.outcome)
        self.run.stops.note_agent_step(stage_id, spec.attempt, result)
        self.run.last_step = result
        return result

    async def _record_instructions(self, spec: AgentStepInput, result: StepResult) -> None:
        """Record on the step's row the instructions its session took while it ran, after those of its context."""
        during = self.run.human.delivered_while_running(spec.stage_id, spec.attempt)
        step_id = result.outputs.get("step_id")
        if not during or not isinstance(step_id, str):
            return
        instructions = [*spec.instructions, *during]
        await self.run.record(
            RECORD_STEP_INSTRUCTIONS,
            StepInstructionsInput(run_id=spec.run_id, step_id=step_id, instructions=instructions),
        )
