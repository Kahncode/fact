"""
What the agent of a seeded chat says and writes (`scripts/seeded_planning.py`), chosen by the chat's first message.

A chat plans an export: two questions, then a parent and one sub-issue with a spec file, which Commit plan writes. One
whose first message names `.fact/` (Settings' AI edit) changes `.fact/project.yaml`, which Open PR opens a PR for.
"""

from dataclasses import dataclass
from typing import Any

from fact.core.chat_questions import ChatQuestion

_OPENING = "I read the task against the code. The spec says nothing of archived items."
_QUESTIONS = (
    ChatQuestion.model_validate(
        {
            "text": "Should the export cover archived items too?",
            "options": [
                {"label": "No", "meaning": "They are rarely needed.", "recommended": True},
                {"label": "Yes", "meaning": "The file then holds everything."},
            ],
        }
    ),
    ChatQuestion.model_validate(
        {
            "text": "Which priority?",
            "options": [
                {"label": "Medium", "meaning": "In its turn.", "recommended": True},
                {"label": "High", "meaning": "Before the others."},
            ],
        }
    ),
)
_REPLY = "Here is a first breakdown: a parent holding the plan and one sub-issue that builds the export."
_PROPOSAL: dict[str, Any] = {
    "commit_title": "docs(spec): items export as CSV, archived ones left out",
    "create": [
        {
            "ref": "parent",
            "title": "feat: export items as CSV",
            "body": "## Goal\n\nExport items as CSV.",
            "labels": ["type:epic"],
            "ready": False,
        },
        {
            "ref": "export",
            "title": "feat(api): the CSV export route",
            "body": "## Goal\n\nThe route.\n\n## Do\n\nAdd `GET /export.csv`.",
            "acceptance_criteria": ["`GET /export.csv` answers the items as CSV"],
            "labels": ["type:feature", "complexity:standard"],
            "parent": "parent",
            "ready": True,
        },
    ],
    "edit": [],
}
_SPEC = "spec/export.md"
_SPEC_DIFF = (
    f"diff --git a/{_SPEC} b/{_SPEC}\nnew file mode 100644\n--- /dev/null\n+++ b/{_SPEC}\n"
    "@@ -0,0 +1,3 @@\n+# Export\n+\n+Items export as CSV, archived ones left out.\n"
)
_FACT_PATH = ".fact/project.yaml"
_FACT_DIFF = (
    f"diff --git a/{_FACT_PATH} b/{_FACT_PATH}\n--- a/{_FACT_PATH}\n+++ b/{_FACT_PATH}\n"
    '@@ -1,2 +1,2 @@\n name: demo\n-fact: "~0.1"\n+fact: ">=0.9"\n'
)


@dataclass(frozen=True)
class Script:
    """The agent's opening reply and its questions, then what a message gets: a reply, a proposal and a changed file."""

    opening: str
    questions: tuple[ChatQuestion, ...]
    reply: str
    proposal: dict[str, Any]
    change: dict[str, str]  # the checkpoint's changed file
    check_passed: bool | None = None  # `fact-check`, after a turn that changed `.fact/`


PLAN = Script(
    opening=_OPENING,
    questions=_QUESTIONS,
    reply=_REPLY,
    proposal=_PROPOSAL,
    change={"path": _SPEC, "status": "A", "diff": _SPEC_DIFF},
)
FACT_CHANGE = Script(
    opening="I read `.fact/` against fact's SDK. The `fact` range in `.fact/project.yaml` is behind the factory's"
    " version. What would you like to change?",
    questions=(),
    reply="I raised the `fact` range in `.fact/project.yaml`; `fact-check` passes.",
    proposal={
        "create": [],
        "edit": [],
        "fact_pr": {
            "title": "chore: raise the fact range",
            "body": "Raises the `fact` range to the factory's version.",
        },
    },
    change={"path": _FACT_PATH, "status": "M", "diff": _FACT_DIFF},
    check_passed=True,
)


def script_of(message: str) -> Script:
    """Return what the agent of a chat started with `message` does."""
    return FACT_CHANGE if ".fact/" in message else PLAN
