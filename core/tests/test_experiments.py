"""Experiments: declared in `.fact/project.yaml`, assigned per run by hashing the experiment with the run id."""

from pathlib import Path

import pytest
from fact.core.config_files import ConfigError
from fact.core.experiments import Assignment, ExperimentConfig, VariantConfig, assign, assign_one
from fact.core.project_config import load_project_config

BASE = "name: p\nfact: '>=0.36'\nrepositories: [{full_name: a/b, role: x}]\n"
RUNS = [f"run{i:05d}" for i in range(10_000)]


def _experiments(tmp_path: Path, variants: str) -> Path:
    (tmp_path / ".fact").mkdir()
    text = f"{BASE}experiments:\n  e:\n    variants: {variants}\n"
    (tmp_path / ".fact" / "project.yaml").write_text(text, encoding="utf-8")
    return tmp_path


def _config(**probabilities: float) -> ExperimentConfig:
    return ExperimentConfig(variants={name: VariantConfig(probability=p) for name, p in probabilities.items()})


@pytest.mark.parametrize(
    ("variants", "field"),
    [
        ("{a: {probability: 0.6}, b: {probability: 0.5}}", "experiments.e: Value error, variants: probabilities"),
        ("{a: {probability: -0.1}}", "experiments.e.variants.a.probability"),
        ("{a: {probability: 1.5}}", "experiments.e.variants.a.probability"),
        ("{default: {probability: 0.5}}", "experiments.e: Value error, variants: default is reserved"),
    ],
)
def test_an_invalid_experiment_fails_to_load_naming_the_field(tmp_path: Path, variants: str, field: str) -> None:
    with pytest.raises(ConfigError, match=field):
        load_project_config(_experiments(tmp_path, variants))


def test_payload_is_any_mapping_and_probabilities_may_add_up_to_one(tmp_path: Path) -> None:
    variants = "{a: {probability: 0.1}, b: {probability: 0.2}, c: {probability: 0.7, payload: {x: [1, {y: z}]}}}"
    config = load_project_config(_experiments(tmp_path, variants)).experiments["e"]
    assert config.variants["c"].payload == {"x": [1, {"y": "z"}]}


def test_assignment_is_the_same_for_the_same_experiment_and_run() -> None:
    config = _config(a=0.5)
    assert [assign_one("e", config, r) for r in RUNS[:100]] == [assign_one("e", config, r) for r in RUNS[:100]]


def test_runs_split_close_to_the_probabilities_in_config_order() -> None:
    config = _config(a=0.1, b=0.3)
    counts = {"a": 0, "b": 0, None: 0}
    for run_id in RUNS:
        got = assign_one("e", config, run_id)
        counts[got.variant if got else None] += 1
    assert counts == pytest.approx({"a": 1000, "b": 3000, None: 6000}, abs=200)  # over 4 standard deviations


def test_a_variant_at_probability_zero_is_assigned_to_no_run_and_can_still_be_forced() -> None:
    config = _config(off=0, on=0.5, also_off=0)
    assert {a.variant for r in RUNS if (a := assign_one("e", config, r)) is not None} == {"on"}
    assert assign({"e": config}, "r1", forced=("e", "also_off")) == {"e": Assignment(variant="also_off")}


def test_experiments_are_assigned_independently() -> None:
    config = _config(on=0.5)
    both = sum(len(assign({"x": config, "y": config}, run_id)) == 2 for run_id in RUNS)  # noqa: PLR2004
    assert both == pytest.approx(2500, abs=200)  # a quarter: one experiment's variant says nothing of the other's


def test_a_run_keeps_only_the_experiments_that_gave_it_a_variant() -> None:
    config = ExperimentConfig(variants={"on": VariantConfig(probability=1, payload={"k": "v"})})
    assert assign({"always": config}, "r1") == {"always": Assignment(variant="on", payload={"k": "v"})}
    assert assign({}, "r1") == {}
