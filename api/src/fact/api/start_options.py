"""What the steps of a start (`fact.api.start_task`) share: what its caller asked, and what it found before its run."""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from fact.api.dry_start import BenchmarkStart, DryStart
from fact.api.run_start import FoundTask
from fact.api.start_pools import Prepared
from fact.api.waiting_starts import WaitingStart
from fact.core.benchmarks import Forced
from fact.core.chat_questions import QuestionAnswer
from fact.core.pools import RunnerPoolSettings
from temporalio.client import Client

if TYPE_CHECKING:
    from fact.api.start_task import RunStart


@dataclass(frozen=True)
class StartOptions:
    """The options of `start_task`, as its caller gave them."""

    body: RunStart
    # the project's planning workflow runs on the task, a session task's only workflow; the task keeps its `task_held`
    # (`run_created`)
    plan: bool
    # the person who starts it (`runs.started_by_user`); None for the scheduler or the factory itself
    user: int | None
    author: str  # names `user` on `body.instructions` and on `message`
    opening_context: str  # `RunInput.opening_context`: AI edit's continuation of an open PR
    workflow: str | None  # the workflow it runs instead of the one `route` would choose: an onboarding restart's
    # a chat's message that resumes its draft: its first turn's prompt (`RunInput.resume_message`)
    message: str
    answers: Sequence[QuestionAnswer]  # what `message` answers
    # a dry run from its base SHAs (`fact.api.dry_start`): it gets no handoff note and is never restarted
    dry: DryStart | None
    # with `dry`, a scoring run of those runs: trigger `score`, `RunInput.scores_runs` (`fact.api.scoring_starts`)
    scores_runs: list[str] | None
    # with `dry`, a benchmark run of its point: trigger `benchmark` (`fact.api.benchmark_starts`). Fresh: it takes none
    # of the task's pending instructions, and gets the variant its comparison forces
    benchmark: BenchmarkStart | None
    choice: (
        str | None
    )  # the chat's pick among its step's choices (`fact.api.chat_choices.start_pick` refuses a bad one)
    prepared: Prepared | None  # the session prepared while its person typed, whose id and pool the run takes
    forced: Forced | None  # the variant Run on a task forces (`fact.api.forced_starts`)
    kept_pool: str | None  # the one pool its run keeps to: a comparison's setup's, or picked in Run on a task
    waiting: str | None  # the run that waited for a runner, which waits again when Temporal does not take it
    # a person's Run now, refused on a task held, an idea or not marked ready (`fact.api.run_now_rule`)
    run_now: bool

    @property
    def restart(self) -> bool:
        return self.body.restart_of is not None

    @property
    def by_hand(self) -> bool:
        """Whether a person starts it now: not the scheduler, a restart, a dry run nor a start that waited."""
        return self.waiting is None and not self.body.scheduled and not self.restart and self.dry is None

    @property
    def asked(self) -> WaitingStart:
        """What a start that waits for a runner keeps of them."""
        return WaitingStart(override_deps=self.body.override_deps, handoff=self.body.handoff)


@dataclass(frozen=True)
class RoutedStart:
    """A start past its refusals: its task with its workflow, and what its run needs, the same for each id it tries."""

    client: Client  # Temporal, in the project's namespace
    found: FoundTask
    workflow_type: str
    pool: RunnerPoolSettings
    pin: dict[str, Any]  # the version that routed it, as `start_workflow` takes it; empty when it was not routed
    picked: dict[str, Any]  # the `RunInput` fields of the chat's pick
    without_slot: bool  # it holds no slot yet and asks for one: a restart, or a start whose one pool takes none now
    bases: dict[str, str]  # a dry run's base SHA of each repository, by full name
