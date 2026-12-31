"""The bodies of a results chat's routes (`fact.api.routers.results_chats`, `fact.api.routers.results_endings`)."""

from fact.api.results_chat_states import ResultsChatState
from fact.core.enums import ChangeSetState
from fact.core.results_endings import EndingName, TakenEnding
from fact.core.tasks import ResultsSubject
from pydantic import BaseModel, Field


class ResultsChatPR(BaseModel):
    repo: str
    number: int
    url: str
    state: ChangeSetState = ChangeSetState.OPEN


class EndingOffer(BaseModel):
    """The ending the agent proposes, worked out now: what its button says and does."""

    name: EndingName
    label: str  # what the button says: `Ship`, or `Run more: 12 runs`
    text: str  # markdown, as the agent wrote it
    runs: int | None = None  # the runs it starts now; None: it starts none
    changes: bool  # it changes `.fact/` in the same chat
    refused: str | None = None  # why it cannot be taken now


class ResultsChat(BaseModel):
    """The chat on a comparison, an experiment or a benchmark task: where it is, and the ending it proposes."""

    project: str
    subject: ResultsSubject
    name: str
    title: str  # the subject's
    key: str | None = None  # its task; None: no chat is open on the subject
    state: ResultsChatState = "none"
    run_id: str | None = None  # its last run
    pr: ResultsChatPR | None = None
    taken: TakenEnding | None = None  # the ending a person took
    offer: EndingOffer | None = None  # None: the agent proposes none, one was taken, or the chat ended


class EndingStartIn(BaseModel):
    name: EndingName
    runs: int = Field(ge=1)  # the runs its button named: refused when it would start another number by now


class EndingStarted(BaseModel):
    comparison: int | None = None  # the comparison that runs them; None: the benchmark task's own runs
    runs: int


class EndingChangeIn(BaseModel):
    name: EndingName


class EndingChanged(BaseModel):
    run_id: str  # the run that goes on with it: the chat's open one, or a new one of its draft
