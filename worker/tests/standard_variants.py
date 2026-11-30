"""`Standard` with its `ChangeSet` declared otherwise: how it merges and classifies are the step's own arguments."""

from typing import Any

from fact.sdk import Agent, ChangeSet, ClassifyRules, workflow
from standard_env import load_standard

Standard = load_standard().Standard


def _ship(**settings: Any) -> ChangeSet:  # noqa: ANN401 - the step's merge and classify arguments
    """`Standard`'s own `ship`, with `settings` in place of its merge and classify arguments."""
    fix = Agent("Fix CI", prompt="fix_ci")
    return ChangeSet(ci_fix=fix, max_ci_fixes=2, on_green="merge_all", rework=Standard.implement, **settings)


@workflow("standard_rebased")
class Rebased(Standard):
    ship = _ship(merge_method="rebase")


@workflow("standard_reviewed")
class Reviewed(Standard):
    """Waits for a person's review whatever classify says, and merges an approved PR with `rebase`."""

    ship = _ship(auto_merge=False, merge_method="rebase")


@workflow("standard_reviews_ambiguous")
class ReviewsAmbiguous(Standard):
    ship = _ship(classify=ClassifyRules(review_spec_ambiguous=True))
