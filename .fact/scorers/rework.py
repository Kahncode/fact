"""
`rework`: what a `standard` run's first review found, how much was fixed afterwards, and how long the coding took.

Read from the run's facts alone (`self.targets`): no agent, no checkout, so no workspace. A run of `standard` gets:

- `review_high`, `review_medium`, `review_low`: the findings of its first completed review, by severity, and
  `criteria_unmet`, the acceptance criteria that review marked not met. The first alone, before any fix of what it
  found: a rework a person asked for is reviewed again, and that review is not counted. A run with no completed review
  gets none of the four, never 0.
- `checks_fixes`, `address_rounds`, `ci_fixes`: the sessions that fixed the checks, addressed the agent review and fixed
  CI, over the whole run, a person's rework included. A session interrupted, stopped at its limit or waiting for an
  answer goes on as a new step, and ends `passed` once: the passed steps are counted, so it counts once.
- `coding_minutes`: the time of every implement, checks fix and address step together, interrupted ones included. CI
  fixes are left out: an experiment on the coder may keep them on another model. Left out when no such step was timed.

A run of another workflow stays unscored: its stages mean something else. Stock: every project extending `stock` gets
it; `sample: 0`, so it scores only what asks for it.
"""

from collections import Counter

from fact.sdk import Review, Scorer, Scores, StepExecutor, scorer
from pydantic import ValidationError

SCORED_WORKFLOW = "standard"
PASSED = "passed"
# an agent step of `standard` as its stage and prompt: a checks fix runs at the implement stage with its own prompt
IMPLEMENT = ("implement", "implement")
CHECKS_FIX = ("implement", "fix_checks")
ADDRESS = ("address", "address_review")
CI_FIX = ("fix_ci", "fix_ci")
CODING = {IMPLEMENT, CHECKS_FIX, ADDRESS}
REVIEW_STAGE = "review"


@scorer("rework", sample=0.0, batch=10)
class Rework(Scorer):
    async def steps(self) -> dict[str, Scores]:
        found: dict[str, Scores] = {}
        for target in self.targets:
            if target.workflow != SCORED_WORKFLOW:
                continue
            sessions = [step for step in target.steps if step.executor == StepExecutor.AGENT]
            passed = Counter((step.stage_id, step.name) for step in sessions if step.outcome == PASSED)
            scores: Scores = {
                "checks_fixes": float(passed[CHECKS_FIX]),
                "address_rounds": float(passed[ADDRESS]),
                "ci_fixes": float(passed[CI_FIX]),
            }
            timed = [s.seconds for s in sessions if (s.stage_id, s.name) in CODING and s.seconds is not None]
            if timed:
                scores["coding_minutes"] = sum(timed) / 60
            answers = [s.answer for s in sessions if s.stage_id == REVIEW_STAGE and s.outcome == PASSED]
            review = next((r for answer in answers if (r := _review(answer)) is not None), None)
            found[target.run_id] = scores if review is None else scores | _review_scores(review)
        return found


def _review(answer: dict[str, object] | None) -> Review | None:
    """Parse a review step's answer as the workflow does; None for one that is no review, such as one with a part missing."""
    try:
        return Review.model_validate({name: (answer or {}).get(name) for name in Review.model_fields})
    except ValidationError:
        return None


def _review_scores(review: Review) -> Scores:
    severities = Counter(finding.severity for finding in review.findings)
    return {
        "review_high": float(severities["high"]),
        "review_medium": float(severities["medium"]),
        "review_low": float(severities["low"]),
        "criteria_unmet": float(len(review.unmet)),
    }
