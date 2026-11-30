"""The `ChangeSet` settings a workflow's code declares, read from its syntax tree for the Settings page."""

import pytest
from fact.api.workflow_steps import ChangeSetSettings, WorkflowCode, change_set_settings, workflow_change_sets
from fact.core.classification import ClassifyRules

HEAD = '@workflow("standard")\nclass Standard(Workflow):\n    ship = '


@pytest.mark.parametrize(
    ("declaration", "expected"),
    [
        ("ChangeSet()", ChangeSetSettings(step="ship")),  # the step's defaults
        (
            "ChangeSet(auto_merge=OFF, classify=ClassifyRules(review_spec_ambiguous=False))",
            ChangeSetSettings(step="ship", auto_merge=False, classify=ClassifyRules(review_spec_ambiguous=False)),
        ),
        (  # code the page cannot read: said as unknown, never as the default
            "ChangeSet(merge_method=pick(), classify=RULES)",
            ChangeSetSettings(step="ship", merge_method=None, classify=None),
        ),
        ("ChangeSet(**options)", ChangeSetSettings(step="ship", merge_method=None, auto_merge=None, classify=None)),
    ],
)
def test_a_change_set_declaration_is_read_without_running_the_code(
    declaration: str, expected: ChangeSetSettings
) -> None:
    source = f"OFF = False\nRULES = make_rules()\n{HEAD}{declaration}\n"
    assert change_set_settings(source) == {"standard": [expected]}


def test_a_file_that_does_not_parse_declares_nothing() -> None:
    assert change_set_settings(f"{HEAD}ChangeSet(\n") == {}


def test_a_workflow_inherits_the_change_set_of_its_base_class() -> None:
    base = f'from fact.sdk import ChangeSet\n\n\n{HEAD}ChangeSet(merge_method="rebase")\n'
    variants = """from base import Standard


@workflow("inherits")
class Inherits(Standard):
    pass


@workflow("overrides")
class Overrides(Standard):
    ship = ChangeSet(auto_merge=False)


@workflow("made")
class Made(Standard):
    ship = make_ship()
"""
    found = workflow_change_sets({"base": base, "variants": variants})

    assert found["inherits"] == WorkflowCode(
        file="variants", change_sets=[ChangeSetSettings(step="ship", merge_method="rebase")]
    )
    assert found["overrides"].change_sets == [ChangeSetSettings(step="ship", auto_merge=False)]
    assert found["made"].change_sets == [  # set by code the page cannot read: unknown, never the base's
        ChangeSetSettings(step="ship", merge_method=None, auto_merge=None, classify=None)
    ]
