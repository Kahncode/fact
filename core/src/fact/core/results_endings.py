"""
The endings of a chat on results (`docs/spec/experiments.md`, A chat on the results), beside those of any chat.

Its agent may propose one in its proposal (`fact.core.proposal.Proposal.ending`), which does nothing: only the person's
click takes it (`fact.api.results_endings`). Ship, Try on live runs and Drop go on in the same chat, whose agent then
changes `.fact/` and proposes its PR as in any chat; Run more, Compare and Run start runs and end it.
"""

from enum import StrEnum

from fact.core.benchmarks import MAX_REPETITIONS
from fact.core.experiments import NAME_PATTERN
from fact.core.tasks.results_keys import ResultsSubject
from pydantic import BaseModel, Field

ENDING_KEY = "ending"  # the run output holding the ending the person took (`TakenEnding`)


class EndingName(StrEnum):
    SHIP = "ship"  # a variant becomes the project's code
    TRY_LIVE = "try_live"  # the experiment, off by default, gives live runs a variant
    RUN_MORE = "run_more"  # the comparison's setups again, with more runs of each, or more tasks
    DROP = "drop"  # the experiment goes, the default stays
    COMPARE = "compare"  # a comparison of an experiment's variants on benchmark tasks
    RUN = "run"  # the benchmark task's runs at the current versions


LABELS = {
    EndingName.SHIP: "Ship",
    EndingName.TRY_LIVE: "Try on live runs",
    EndingName.RUN_MORE: "Run more",
    EndingName.DROP: "Drop",
    EndingName.COMPARE: "Compare",
    EndingName.RUN: "Run",
}
# the endings that change `.fact/`, in the same chat, which then opens a PR
CHANGES = frozenset({EndingName.SHIP, EndingName.TRY_LIVE, EndingName.DROP})
ENDINGS_OF = {
    ResultsSubject.COMPARISON: (EndingName.SHIP, EndingName.TRY_LIVE, EndingName.RUN_MORE, EndingName.DROP),
    ResultsSubject.EXPERIMENT: (EndingName.SHIP, EndingName.DROP, EndingName.COMPARE),
    ResultsSubject.BENCHMARK: (EndingName.RUN, EndingName.COMPARE),
}


class ProposedEnding(BaseModel):
    """The ending the agent proposes: which, why, and what it needs to be done as it stands."""

    name: EndingName = Field(description="The ending, one of those the context lists for this chat.")
    text: str = Field(
        description="What the person reads above the button, in markdown: what it does, on what evidence, and what it costs "
        "or risks. A few short paragraphs."
    )
    experiment: str | None = Field(
        default=None,
        pattern=NAME_PATTERN,
        description="`compare` only: the declared experiment whose variants to compare.",
    )
    variants: list[str] = Field(
        default_factory=list,
        description="`ship` and `try_live`: the one variant. `compare`: the arms, the default included. Else empty.",
    )
    tasks: list[str] = Field(
        default_factory=list,
        description="`run_more` and `compare`: the keys of the benchmark tasks to run on. Else empty.",
    )
    runs_each: int | None = Field(
        default=None,
        ge=1,
        le=MAX_REPETITIONS,
        description="`run_more` and `compare`: the runs of each arm on each task in all, those already done counted.",
    )


class TakenEnding(BaseModel):
    """The ending a person took, recorded on the chat's run (`ENDING_KEY`)."""

    name: EndingName
    variants: list[str] = Field(default_factory=list)  # the variant taken, or the setups of the comparison started
    by: str = ""
    runs: int | None = None  # the runs it queued, for one that starts runs
    comparison: int | None = None  # the comparison it started or added to
