"""
Agent sessions, a component of the run: run a session and resume it when that may help.

When to resume is decided in `fact.sdk.sessions`. A session the account's usage limit refused is no failure: the run
waits for the reset and resumes the same session (`fact.sdk.pool_holds`), as many times as it is refused, and a
session the machine could not sign in for waits until a person fixed it (`fact.sdk.runner_configuration`). One stopped
at the step's time or turn limit goes on while it makes progress (`fact.sdk.session_limits`). Before each
session, a paused pool holds the run (`PoolHoldSteps.before_step`), then its workspace is prepared, then its harness
chosen when it has a chooser (`fact.sdk.run_machine`): the machine may be another than the last session's.

The `Agent` step type (`fact.sdk.steps`) runs its sessions here, as do the library steps. `AgentSteps` uses the run's
`input`, `workspace`, `next_attempt`, `human` (steering: `take_steering`, `while_running`, `delivered_while_running`; notes), `stops.note_agent_step`, `asking.ask_person`, `base_sync.base_merges`, `record`,
`activity` and `pull_requests.remember`.
"""

from dataclasses import replace
from typing import TYPE_CHECKING

from temporalio import workflow
from temporalio.exceptions import ActivityError

with workflow.unsafe.imports_passed_through():
    from fact.core.activity_contract import AGENT_STEP, RECORD_STEP_INSTRUCTIONS
    from fact.core.enums import HumanNeed, StepOutcome
    from fact.core.gates import GateDecision, SteeringInstruction
    from fact.core.harness_spec import LIVE_SESSION, RESUME, STEER, Harness
    from fact.core.step_inputs import AgentStepInput, StepInstructionsInput
    from fact.core.types import StepResult, WorkspaceHandle
    from fact.sdk.component import Component
    from fact.sdk.needs import need_of, resume_context, stopped_by, superseded
    from fact.sdk.run_instructions import received, with_run_instructions
    from fact.sdk.run_machine import HarnessChooser
    from fact.sdk.session_calls import Call, Options, Turn, call_on, past_limit, waited, whole_context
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
    from fact.sdk.step_defaults import activity_duration, resolve, timeout_s

if TYPE_CHECKING:
    from fact.sdk.run import Run

NOTE_AUTHOR = "unknown"  # who wrote a gate's note queued as an instruction: a gate's answer does not say
NOTHING_TO_DO = "nothing_to_do"  # an answer's `status` when nothing in the repositories needs changing


class AgentSteps(Component):
    def __init__(self, run: Run) -> None:
        super().__init__(run)
        self._ran_on: dict[str, Harness] = {}  # by session id, the harness it ran on

    async def session(  # noqa: PLR0913 - the session's options, each a keyword
        self,
        stage_id: str,
        prompt: str,
        context: str = "",
        *,
        pr_text: bool = True,
        ask: bool = True,
        writes: bool = True,
        harness: Harness | HarnessChooser | None = None,
        set_up: bool = True,
        supersede_on_base_merge: bool = False,
        hand_back: HandBack | None = None,
    ) -> StepResult:
        """
        Run an agent session on `.fact/prompts/<prompt>.md` and return its last step's result: branch on its outcome.

        The session is resumed once (a new attempt of the stage) if the worker stopped during it, or if the agent
        answered `blocked` with `retryable: true`; a step ending `failed_error` is tried once more, its session resumed
        when it has one; see `fact.sdk.sessions`. A session the usage limit refused waits for the reset and is resumed,
        counting toward neither (`fact.sdk.pool_holds`), as one its step's limit paused is (`fact.sdk.session_limits`).
        With `ask`, a session answering `blocked` with a `human_need` (an action to take, or a `question`; else its
        `blocker`) asks a person on the task (`fact.sdk.asking`) and is resumed with the answer, as many times as it asks; one the person stops stays
        `needs_human`. A passed session answering `nothing_to_do`, or one resumed after a person did what it asked,
        gives the run its `nothing_to_do` summary: a run that ends with no change ends `nothing_to_do` with it, and
        closes its task (`fact.sdk.lifecycle`). Nothing else is retried. With
        `pr_text`, a passed session's `title` and `summary` replace earlier ones for the PR (off for a review: it
        changes nothing); its `assumptions` and `spec_ambiguous` are always kept. The run's instructions
        (`RunInput.instructions`) go into every new session's context (`fact.sdk.run_instructions`); a person's instruction
        (Add instruction, the `instruct` signal) reaches the running session when its harness declares `steer`
        (`HumanSteps.while_running`), else it goes at the end of the next session's context. Without `writes`, a session that moved a
        branch head gets a warning on its step. `harness` is the step's own (`fact.sdk.harness`); None, its workflow's,
        else the SDK's default (`Run.chosen_harness`). A harness without `resume` never resumes: a retry starts the
        session over with its first context, as does a resume whose chooser now returns another harness. Without `set_up`, the session runs in the run's checkout without the repositories'
        `setup` (`Run.checkout`): a framework session that reads only its context and the prompts.

        Once a person approved, the workspace is prepared before the resume (`Run.workspace`, which takes the base
        into a resumed branch the base moved past). With `supersede_on_base_merge` (a CI fix: its question is about a
        result on the old head), a base merged into the branch since the question ends the session instead: it is not
        resumed, its result is `superseded` (passed, `outputs.superseded`), and the person's note is queued for the
        next session (`HumanSteps.steer`). Without it, the answer still applies to the work: the session resumes.

        `hand_back` sees each blocked result first (`fact.sdk.sessions.HandBack`): one it takes back is returned at once,
        neither resumed nor asked about (a CI fix's temporary cause, `fact.sdk.ci_reruns`).
        """
        options = Options(writes=writes, harness=harness, set_up=set_up, hand_back=hand_back)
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
                note = SteeringInstruction(text=answered.answer.note, author=NOTE_AUTHOR)
                self.run.human.steer(note)  # an empty note queues nothing
                return superseded(need)
            reply = resume_context(need, answered)
            over = f"{context}\n\n{reply}"  # no session to resume: start it over, answered
            session = result.session_id
            result = await self._resumed(stage_id, prompt, reply if session else over, session, options, over=over)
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
        harness: Harness | HarnessChooser | None = None,
        instructions: str | None = None,
        anew: str | None = None,
    ) -> StepResult:
        """
        One turn of an interactive step (`fact.sdk.interactive`): resume session `resume` with the person's `message`.

        Without a session to resume, the prompt starts one, `message` its context (the opening turn). With
        `instructions` (a harness declaring them), the prompt rendered on them, and the run's instructions, is the
        session's instructions on every turn, and `message` the whole prompt. The turn is resumed and retried as any
        session is (`_resumed`), but never asks a person: one is already there. `anew` is the whole prompt of a new
        session, for a harness that cannot go on with `resume` or takes no instructions (`call_on`).
        """
        as_is = resume is not None or instructions is not None  # `message` is the prompt as it is
        options = Options(
            writes=turn.writes, turn=turn, message=as_is, harness=harness, instructions=instructions, anew=anew
        )
        return await self._resumed(stage_id, prompt, message, resume, options)

    async def _ready(self, stage_id: str, resume: str | None, options: Options) -> tuple[WorkspaceHandle, Harness]:
        """Wait out a paused pool's hold, prepare the workspace, then choose the session's harness on its machine."""
        await self.run.pool_holds.before_step(stage_id, resume)
        handle = await (self.run.workspace() if options.set_up else self.run.checkout())
        return handle, await self.run.chosen_harness(options.harness)

    def harness_of(self, session_id: str | None) -> Harness | None:
        """Return the harness that ran the session; None when it is not known."""
        return self._ran_on.get(session_id) if session_id is not None else None

    def note_harness(self, session_id: str, harness: Harness) -> None:
        self._ran_on[session_id] = harness

    async def _resumed(  # noqa: PLR0913 - the session's parts
        self,
        stage_id: str,
        prompt: str,
        context: str,
        resume: str | None,
        options: Options,
        *,
        over: str | None = None,
    ) -> StepResult:
        """
        Run (or resume) a session, resuming it as `fact.sdk.sessions` says; return its last step's result.

        A person's `message` is sent once; the resumes that follow use the resume prompt. `over` is what the session
        starts over with when it cannot be resumed (None: `context`): its harness cannot, or another one is chosen.
        """
        first_context = context if over is None else over
        resumes = errors = 0
        while True:
            handle, harness = await self._ready(stage_id, resume, options)
            call = call_on(harness, Call(resume, context, options), self.harness_of(resume), first_context)
            options, can_resume = call.options, harness.can(RESUME)
            first_context = whole_context(options, first_context)
            try:
                result = await self._agent_session(stage_id, prompt, call, handle, harness)
            except ActivityError as exc:
                resume = interrupted_session(exc) if can_resume else None
                if resume is None or resumes == MAX_RESUMES:
                    raise
                resumes += 1
                self._ran_on[resume] = harness
                workflow.logger.warning("%s: worker stopped during the session; resuming %s", stage_id, resume)
                context, options = INTERRUPTED, replace(options, message=False)
                continue
            paused = await past_limit(self.run, stage_id, result, options)
            going = paused or await waited(self.run, stage_id, harness, result, first_context, call)
            if going is not None:  # no failure: it goes on, counting no retry
                resume, context, options = going.resume, going.context, going.options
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
        self, stage_id: str, prompt: str, call: Call, handle: WorkspaceHandle, harness: Harness
    ) -> StepResult:
        run, resume, context, options = self.run.input, call.resume, call.context, call.options
        limits = resolve(run.step_defaults).agent
        # an interactive turn keeps its agent alive for the step's idle window, where the harness can
        live = options.turn is not None and harness.can(LIVE_SESSION)
        early = options.turn.early if options.turn else None
        note = await options.turn.begin(self.run, handle) if options.turn else None  # last: a command stays first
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
            context="\n\n".join(filter(None, [steering_context(own, steered), note])),
            harness=harness,
            max_turns=limits.max_turns,
            timeout_s=timeout_s(limits),
            max_continuations=limits.max_continuations or 0,
            limits_reached=list(options.limits_reached),
            permission_mode=limits.permission_mode,
            home_repo=run.home_repo,
            resume_session_id=resume,
            handoff_run_id=run.handoff_run_id,
            writes=options.writes,
            message=options.message,
            output_schema=options.turn.output_schema if options.turn else None,
            message_at=options.turn.message_at if options.turn else None,
            factory_prompts=run.built_in,
            keep_alive_s=run.idle_stop.total_seconds() if live else None,
            steering=steering,
            instructions=[*([] if resume else received(run.instructions)), *steered],
            instructions_context=rules,
        )
        duration = activity_duration(limits)
        running = self.run.activity(AGENT_STEP, spec, StepResult, max_duration=duration)
        if early is not None:
            running = early.watch(self.run, running)
        result = await (self.run.human.while_running(spec, running, duration) if steering else running)
        if result.session_id is not None:
            self._ran_on[result.session_id] = harness
        await self._record_instructions(spec, result)
        self.run.human.note_outcome(stage_id, spec.attempt, result.outcome)
        self.run.stops.note_agent_step(stage_id, spec.attempt, result)
        self.run.last_step = result
        return result

    async def _record_instructions(self, spec: AgentStepInput, result: StepResult) -> None:
        """Record on the step's row the instructions its session took while it ran, after those of its context."""
        during = self.run.human.delivered_while_running(spec.stage_id, spec.attempt)
        if not during or result.step_id is None:
            return
        instructions = [*spec.instructions, *during]
        await self.run.record(
            RECORD_STEP_INSTRUCTIONS,
            StepInstructionsInput(run_id=spec.run_id, step_id=result.step_id, instructions=instructions),
        )
