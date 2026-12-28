"""
Which steps owe a cost: those that ran a model, for which none is an unknown cost, counted apart and never 0.

An agent step always did (it has a harness); any other did when its script said which model it called
(`steps.served_model`). A step that ran none, such as a check or a gate, has no cost to know.
"""

from fact.core.models import Step
from sqlalchemy import ColumnElement, and_, or_


def ran_a_model() -> ColumnElement[bool]:
    """Match a step that ran a model."""
    return or_(Step.harness.is_not(None), Step.served_model.is_not(None))


def costed() -> ColumnElement[bool]:
    """Match a step whose cost counts: a known one, or an unknown one."""
    return or_(Step.cost_usd.is_not(None), ran_a_model())


def cost_unknown() -> ColumnElement[bool]:
    """Match a step that ran a model without a known cost."""
    return and_(ran_a_model(), Step.cost_usd.is_(None))


def has_unknown_cost(step: Step) -> bool:
    """Say whether a step read from the database ran a model without a known cost, as `cost_unknown` does."""
    return step.cost_usd is None and (step.harness is not None or step.served_model is not None)
