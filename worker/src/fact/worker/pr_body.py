"""
The PR description: the project's part, filled from a template, and the framework's, added to whatever body it got.

The default `describe` slot fills `.fact/templates/pr_body.md` of the home repository, or the default template
(`templates/pr_body.md`) when the project has none, from the run's data and its agents' answers (`describe_values`,
`render_description`). Whatever body the slot wrote, the framework adds only the `## Review` section once the change
set is classified, and its footer: the marker, the line linking (or closing) the task's issue and the run link
(`full_body`).
"""

from pathlib import Path
from string import Template

from fact.core.activity_inputs import CheckResult, CriterionResult
from fact.core.change_set_inputs import DescribeChangeSetInput
from fact.core.classification import Classification, ClassifierAnswer, asks_for_review
from fact.core.github import AUTO_MERGE_LABEL, NEEDS_REVIEW_LABEL
from fact.core.tasks import parse_key
from fact.core.types import Task

__all__ = [
    "PROJECT_TEMPLATE",
    "CheckResult",
    "CriterionResult",
    "PRTemplateError",
    "describe_values",
    "full_body",
    "issue_reference",
    "render_description",
    "task_link",
]

DEFAULT_TEMPLATE_PATH = Path(__file__).parent / "templates" / "pr_body.md"
PROJECT_TEMPLATE = ".fact/templates/pr_body.md"  # in the home repository: replaces the default template
FOOTER_MARKER = "<!-- fact:footer -->"  # where the framework's part of the description starts


class PRTemplateError(ValueError):
    """The PR template uses an unknown `$placeholder`, or a lone `$`."""


def _issue(task: Task) -> str | None:
    """`owner/repo#12` for a GitHub issue task, the form GitHub autolinks from any repository; else None."""
    parsed = parse_key(task.key)
    return f"{parsed.repo}#{parsed.id}" if parsed.prefix == "gh" else None


def task_link(task: Task) -> str:
    """`owner/repo#12: title` for an issue, `<id>: title` for any other task (an internal task's name)."""
    return f"{_issue(task) or task.id}: {task.title}"


def issue_reference(task: Task, *, closes: bool = True) -> str | None:
    """
    Return the line linking the PR to its issue; None for a task that is not a GitHub issue.

    `Closes owner/repo#12` when the PR does the task: GitHub links the two and closes the issue on merge. Otherwise
    `Part of owner/repo#12` links without closing: a chat's `.fact/` change, whose plan says what becomes of its task.
    """
    issue = _issue(task)
    if issue is None:
        return None
    return f"Closes {issue}" if closes else f"Part of {issue}"


def _checks(results: list[CheckResult]) -> str:
    if not results:
        return "(no checks ran)"
    lines = []
    for r in results:
        first = r.summary.strip().splitlines()[0] if r.summary.strip() else ""
        lines.append(f"- **{r.name}**: {r.outcome}" + (f" ({first})" if first else ""))
    return "\n".join(lines)


def _cell(text: str) -> str:
    """One markdown table cell: pipes escaped, line breaks folded."""
    return " ".join(text.replace("|", "\\|").split()) or "-"


def _criteria(task: Task, reviewed: list[CriterionResult]) -> str:
    """Render the last verdict per criterion as a table, else the task's criteria as an unchecked list."""
    if not reviewed:
        return "\n".join(f"- [ ] {c}" for c in task.acceptance_criteria) or "(none listed)"
    rows = [f"| {_cell(c.text)} | {'✅ met' if c.met else '❌ not met'} | {_cell(c.evidence)} |" for c in reviewed]
    return "\n".join(["| Criterion | Review | Evidence |", "| --- | --- | --- |", *rows])


def _assumptions(assumptions: list[str], *, spec_ambiguous: bool) -> str:
    """Return the `## Assumptions` section, between blank lines; empty when there is nothing to say."""
    if not assumptions and not spec_ambiguous:
        return ""
    lines = ["The implementation found the spec ambiguous."] if spec_ambiguous else []
    if assumptions:
        lines.append("\n".join(f"- {' '.join(a.split())}" for a in assumptions))
    return "\n## Assumptions\n\n" + "\n\n".join(lines) + "\n"


def _where(file: str, line: int | None) -> str:
    if not file:
        return ""
    return f"`{file}:{line}` " if line is not None else f"`{file}` "


def _judgment(name: str, value: str | None, reason: str) -> str:
    if value is None:
        return f"- **{name}**: not judged"
    return f"- **{name}**: {value.replace('_', '-')}" + (f": {' '.join(reason.split())}" if reason.strip() else "")


def _rated(answer: str, confidence: float | None) -> str:
    return answer if confidence is None else f"{answer} ({confidence:.0%})"


def _yes(value: bool) -> str:  # noqa: FBT001 - a cell's value
    return "yes" if value else "no"


def _answers(judged: Classification | ClassifierAnswer) -> list[str]:
    """Return a column of the comparison: its risk, door and security answers, and whether they ask for a review."""
    if judged.risk is None or judged.door is None:
        return ["no answer"] * 4
    security = bool(judged.security_findings if isinstance(judged, Classification) else judged.security_concern)
    return [
        _rated(judged.risk, judged.risk_confidence),
        _rated(_yes(judged.door == "one_way"), judged.door_confidence),
        _rated(_yes(security), judged.security_confidence),
        _yes(asks_for_review(judged.risk, judged.door, security_concern=security)),
    ]


def _comparison(classification: Classification) -> list[str]:
    """Return the part comparing the session's answers with the classifier's; none without a configured classifier."""
    classifier = classification.classifier
    if classifier is None:
        return []
    questions = ("Risk", "One-way door", "Security concern", "Would ask for review")
    rows = zip(questions, _answers(classification), _answers(classifier), strict=True)
    name = f"Classifier `{_cell(classifier.model)}`" if classifier.model else "Classifier"
    table = [f"| | LLM session | {name} |", "| --- | --- | --- |", *(f"| {' | '.join(row)} |" for row in rows)]
    parts = ["### Session and classifier", "\n".join(table)]
    if classifier.no_answer:
        parts.append(f"The classifier gave no answer: {' '.join(classifier.no_answer.split())}")
    parts.append(
        "The session's confidence is its own estimate, not a probability like the classifier's. When both would "
        "ask for a review, a person reviews the change. The last row leaves the signals aside."
    )
    return parts


def _review(classification: Classification | None) -> str:
    """Return the `## Review` section, between blank lines; empty before the change set is classified."""
    if classification is None:
        return ""
    c = classification
    if c.route == "auto_merge":
        verdict = f"**Auto-merge** (`{AUTO_MERGE_LABEL}`): no signal asks for a human's review."
    else:
        why = "\n".join(f"- {' '.join(r.split())}" for r in c.reasons)
        # a rework may have settled every reason: a person still reviews it
        verdict = f"**Needs review** (`{NEEDS_REVIEW_LABEL}`)" + (f":\n\n{why}" if why else ".")
    signals = [
        f"- `{s.name}`" + (": " + ", ".join(f"`{p.path}`" for p in s.paths) if s.paths else "") for s in c.signals
    ]
    judged = [_judgment("Risk", c.risk, c.risk_reason), _judgment("Door", c.door, c.door_reason)]
    findings = [f"- {_where(f.file, f.line)}{' '.join(f.message.split())}" for f in c.security_findings]
    parts = [
        verdict,
        "### Signals\n\n" + ("\n".join(signals) or "None."),
        "### Risk and reversibility\n\n" + "\n".join(judged),
        "### Security findings\n\n" + ("\n".join(findings) or "None."),
        *_comparison(c),
    ]
    return "\n## Review\n\n" + "\n\n".join(parts) + "\n"


def describe_values(spec: DescribeChangeSetInput) -> dict[str, str]:
    """Return what a PR template's placeholders stand for: the run's data and what its agents answered."""
    task = spec.task
    return {
        "title": spec.title,
        "summary": spec.summary.strip() or "(no summary)",
        "assumptions": _assumptions(spec.assumptions, spec_ambiguous=spec.spec_ambiguous),
        "task": task_link(task),
        "task_id": task.id,
        "task_title": task.title,
        "acceptance_criteria": _criteria(task, spec.criteria),
        "checks": _checks(spec.check_results),
    }


def default_template() -> str:
    return DEFAULT_TEMPLATE_PATH.read_text(encoding="utf-8")


def render_description(template: str, values: dict[str, str]) -> str:
    """Fill a PR template (`string.Template`: `$$` is a literal `$`); an unknown `$name` raises `PRTemplateError`."""
    try:
        return Template(template).substitute(values)
    except KeyError as exc:
        msg = f"unknown placeholder ${exc.args[0]} in the PR template; known: {', '.join(sorted(values))}"
        raise PRTemplateError(msg) from exc
    except ValueError as exc:
        msg = f"invalid placeholder in the PR template: {exc}; write $$ for a literal $"
        raise PRTemplateError(msg) from exc


def full_body(
    body: str, *, task: Task, run_url: str, classification: Classification | None = None, closes: bool = True
) -> str:
    """
    Return the PR's description: `body` (the `describe` slot's), `## Review` once classified, then the footer.

    `closes`: whether merging the PR closes the task's issue, or it only links it (`issue_reference`). The
    description becomes the squash commit's body, so the assumptions a body lists stay in git history.
    """
    footer = [FOOTER_MARKER]
    if reference := issue_reference(task, closes=closes):
        footer.append(reference)
    footer.append(f"[fact run]({run_url})" if run_url else "fact run: (no link)")
    return f"{body.rstrip()}\n{_review(classification)}\n---\n\n" + "\n\n".join(footer) + "\n"
