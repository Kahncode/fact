"""`Standard`'s stage manifest, derived from its stage attributes: the graph it had when it was written out by hand."""

import ast

from fact.core.enums import StepExecutor
from fact.core.stage_manifest_models import shape
from standard_env import WORKFLOWS_DIR, load_standard

AGENT, SHELL, GATE, GITHUB = StepExecutor.AGENT, StepExecutor.SHELL, StepExecutor.GATE, StepExecutor.GITHUB
# the `@stages` list `Standard` declared before its stages became attributes (`address_review` is now `address`)
WRITTEN_OUT = [
    ("prepare", "Prepare workspace", SHELL, None),
    ("setup", "Set up workspace", SHELL, None),
    ("checkpoint", "Checkpoint", SHELL, None),
    ("implement", "Implement", AGENT, None),
    ("lint", "Lint", SHELL, "implement"),
    ("test", "Test", SHELL, "implement"),
    ("fact_check", "Check .fact/", SHELL, "implement"),
    ("review", "Review", AGENT, None),
    ("address", "Address review", AGENT, "lint"),
    ("learn", "Learn", AGENT, None),
    ("push", "Push", SHELL, None),
    ("open_pr", "Open PR", GITHUB, None),
    ("wait_for_ci", "Wait for CI", GITHUB, "fix_ci"),
    ("fix_ci", "Fix CI", AGENT, "open_pr"),
    ("rerun_ci", "Re-run CI", GITHUB, None),
    ("describe_change", "Describe the change", AGENT, None),
    ("classifier", "Classify (Jev)", SHELL, None),
    ("classify", "Classify (LLM)", AGENT, None),
    ("label_prs", "Label PRs", GITHUB, None),
    ("wait_for_review", "Wait for review", GATE, None),
    ("review_reply", "Reply to review", AGENT, "implement"),
    ("merge", "Merge", GITHUB, None),
    ("sync_base", "Merge base branch", SHELL, None),
    ("resolve_conflicts", "Resolve conflicts", AGENT, "sync_base"),
    ("needs_human", "Ask Human", GATE, None),
    ("answer", "Read the answer", AGENT, None),
    ("follow_ups", "File follow-ups", GITHUB, None),
]


def test_standards_manifest_is_derived_from_its_stage_attributes() -> None:
    manifest = load_standard().Standard.manifest()
    assert [(s["id"], s["label"], s["executor"], s["loops_to"]) for s in manifest] == WRITTEN_OUT
    # the workflow version's shape: a stage's place in the graph is no part of it
    assert shape(manifest) == tuple((stage_id, executor, loops_to) for stage_id, _, executor, loops_to in WRITTEN_OUT)


def test_standards_manifest_says_how_its_stages_connect() -> None:
    manifest = load_standard().Standard.manifest()
    assert {s["id"]: (s["leaves_from"], s["returns_to"]) for s in manifest if s["place"] == "alternative_path"} == {
        "fact_check": ("test", None),
        "address": ("review", "lint"),
        "fix_ci": ("wait_for_ci", "open_pr"),
        "rerun_ci": ("wait_for_ci", "wait_for_ci"),
        "review_reply": ("wait_for_review", None),  # further back, to its `loops_to`
        "sync_base": ("merge", "wait_for_ci"),
        "resolve_conflicts": ("merge", "wait_for_ci"),
    }
    assert [s["id"] for s in manifest if s["place"] == "any_agent_step"] == ["needs_human", "answer"]
    assert [s["id"] for s in manifest if s["place"] == "folded"] == ["checkpoint", "push"]
    assert [s["id"] for s in manifest if s["hidden_until_started"]] == ["fact_check"]
    # every other stage is on the main path, and only an alternative path leaves or returns
    assert not any(s["leaves_from"] or s["returns_to"] for s in manifest if s["place"] != "alternative_path")


def test_no_stage_id_is_written_twice_in_standard() -> None:
    tree = ast.parse((WORKFLOWS_DIR / "standard.py").read_text(encoding="utf-8"))
    strings = [n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str)]
    ids = {i for i, *_ in WRITTEN_OUT}
    # a stage's id is its attribute's name; what is left are values that share a name, such as the `fix_ci` prompt
    assert [s for s in ids if strings.count(s) > 1] == []
