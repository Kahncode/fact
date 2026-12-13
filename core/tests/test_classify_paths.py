from fact.core.classification import ClassifyPaths, ClassifyRules, with_project_paths


def test_the_projects_paths_add_to_the_steps_own_each_glob_once() -> None:
    rules = ClassifyRules(schema_paths=["db/**"], always_review_paths=["core/**"], review_spec_ambiguous=False)
    paths = ClassifyPaths(always_review_paths=["sdk/**", "core/**"], review_before_merge_paths=[".github/**"])

    merged = with_project_paths(rules, paths)

    assert merged.always_review_paths == ["core/**", "sdk/**"]
    assert merged.review_before_merge_paths == [".github/**"]
    assert (merged.schema_paths, merged.review_spec_ambiguous) == (["db/**"], False)  # the step's own, kept


def test_no_project_paths_leave_the_steps_rules_alone() -> None:
    rules = ClassifyRules(always_review_paths=["core/**"])
    assert with_project_paths(rules, ClassifyPaths()) == rules
