"""Worker generation records: numbered in creation order, the newest last."""

import json
from pathlib import Path

import pytest
from fact.core import generations
from fact.core.generations import Generation, GenerationError


def test_each_generation_is_newer_than_the_last_and_keeps_its_projects(tmp_path: Path) -> None:
    first = generations.create(tmp_path, "a" * 40)
    generations.write(tmp_path, Generation(first.id, first.factory, {"acme": "c" * 40}, {"acme": "d" * 40}))
    for _ in range(9):
        generations.create(tmp_path, "b" * 40)
    (tmp_path / "notes.json").write_text("{}", encoding="utf-8")  # not a generation: skipped
    (tmp_path / "11-bbbbbbbbbbbb.json").write_text("{", encoding="utf-8")  # unreadable: skipped

    found = generations.all_generations(tmp_path)

    assert [g.number for g in found] == list(range(1, 11))  # numeric order: 10 is after 9
    assert found[0] == Generation("1-aaaaaaaaaaaa", "a" * 40, {"acme": "c" * 40}, {"acme": "d" * 40})
    assert found[0].versions() == [("wf-acme", f"{'a' * 12}+{'d' * 40}")]  # the build id: factory + config version
    assert generations.newest(tmp_path) == found[-1]


def test_an_id_that_is_not_a_generation_is_refused(tmp_path: Path) -> None:
    with pytest.raises(GenerationError, match="invalid generation id"):
        generations.read(tmp_path, "../escape")


def test_a_new_generation_is_starting_until_its_worker_marks_it_started(tmp_path: Path) -> None:
    first = generations.create(tmp_path, "a" * 40)
    assert not generations.started(tmp_path, first.id)

    generations.mark_started(tmp_path, first.id)
    assert generations.started(tmp_path, first.id)

    second = generations.create(tmp_path, "b" * 40)
    generations.delete(tmp_path, second.id)  # its worker failed to start
    assert generations.newest(tmp_path) == first


def test_a_record_from_before_config_versions_keeps_its_home_sha_build_ids(tmp_path: Path) -> None:
    (tmp_path / "1-aaaaaaaaaaaa.json").write_text(
        json.dumps({"factory": "a" * 40, "projects": {"acme": "c" * 40}}), encoding="utf-8"
    )  # as an older pin's worker wrote it: no `configs`

    old = generations.read(tmp_path, "1-aaaaaaaaaaaa")

    assert old.build_id("acme") == f"{'a' * 12}+{'c' * 40}"  # the build id its runs are pinned to
    assert old.versions() == [("wf-acme", f"{'a' * 12}+{'c' * 40}")]


def test_a_generation_supersedes_an_older_one_with_the_same_build_ids() -> None:
    older = Generation("1-aaaaaaaaaaaa", "a" * 40, {"acme": "c" * 40}, {"acme": "d" * 40})
    same_tree = Generation("2-aaaaaaaaaaaa", "a" * 40, {"acme": "e" * 40}, {"acme": "d" * 40})  # commit outside .fact/
    new_tree = Generation("3-aaaaaaaaaaaa", "a" * 40, {"acme": "f" * 40}, {"acme": "9" * 40})

    assert same_tree.supersedes(older)
    assert not new_tree.supersedes(older)
    assert not same_tree.supersedes(Generation("0-aaaaaaaaaaaa", "a" * 40))  # nothing recorded: nothing to leave


def test_a_generation_serves_the_built_in_workflows_it_recorded_as_a_deployment_of_their_own(tmp_path: Path) -> None:
    refused = Generation("1-aaaaaaaaaaaa", "a" * 40, builtins={"acme": "e" * 40})  # acme's own version never loaded
    generations.write(tmp_path, refused)

    assert generations.read(tmp_path, refused.id).versions() == [("builtin-acme", f"{'a' * 12}+{'e' * 40}")]


def test_the_base_of_a_version_is_kept_while_the_generation_serves_it(tmp_path: Path) -> None:
    generation = Generation(
        f"1-{'f' * 12}",
        "f" * 40,
        projects={"acme": "1" * 40},
        configs={"acme": "c1"},
        draining={"acme": {"2" * 40: "c2"}},
        bases={"c1": "b1", "c2": "b2", "c0": "b0"},
    )
    generations.write(tmp_path, generation.in_use())

    assert generations.read(tmp_path, generation.id).bases == {"c1": "b1", "c2": "b2"}  # c0 is no version it serves
