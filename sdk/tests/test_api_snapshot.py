"""The committed SDK API snapshot matches the live SDK, and a change to it cannot land without moving the version."""

import copy
import json
import subprocess
from pathlib import Path

import pytest
from fact.sdk import Workflow
from fact.sdk.api_snapshot import (
    REGENERATE_COMMAND,
    SNAPSHOT_PATH,
    check,
    dump,
    live_snapshot,
    read_snapshot,
    refusal,
    write_snapshot,
)

BASE = "0.1.0"  # the published version these tests move from
DEFAULT_BRANCH = "origin/main"  # what this branch merges into


@pytest.fixture
def published() -> dict:
    return live_snapshot(BASE)


def test_committed_snapshot_matches_the_live_sdk() -> None:
    problems = check(read_snapshot(), live_snapshot())
    assert not problems, "\n".join(problems)


def test_snapshot_file_is_exactly_what_the_script_writes() -> None:
    assert SNAPSHOT_PATH.read_bytes() == dump(live_snapshot()).encode("utf-8")


async def _changed_gate(self: Workflow, stage_id: str, prompt: str) -> None: ...


def test_a_changed_signature_without_moving_the_version_fails(published: dict, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(Workflow, "gate", _changed_gate)

    problems = check(published, live_snapshot(BASE))

    assert "still 0.1.0" in problems[0]
    assert any("/sdk/Workflow/members/gate" in line for line in problems)


def test_a_removal_that_moves_only_the_patch_fails(published: dict) -> None:
    live = copy.deepcopy(published) | {"version": "0.1.1"}
    del live["sdk"]["Stage"]

    problems = check(published, live)

    assert "needs a minor bump from 0.1.0, but 0.1.1 moves only the patch" in problems[0]
    assert "removed /sdk/Stage" in problems[1]
    assert not refusal(published, live | {"version": "0.2.0"})  # the minor is enough: regenerate


def test_a_newly_required_project_yaml_field_is_breaking(published: dict) -> None:
    live = copy.deepcopy(published) | {"version": "0.1.1"}
    live["project_yaml"]["required"].append("owner")

    assert "needs a minor bump" in refusal(published, live)[0]


def test_an_addition_needs_the_patch_then_a_regenerated_snapshot(published: dict, tmp_path: Path) -> None:
    live = copy.deepcopy(published)
    live["sdk"]["Notebook"] = {"entry_type": "class", "signature": "(label: str) -> None", "members": {}}
    assert "still 0.1.0" in check(published, live)[0]

    live["version"] = "0.1.1"
    assert check(published, live) == [f"the SDK API snapshot is not at fact 0.1.1: run `{REGENERATE_COMMAND}`"]

    path = tmp_path / "api-snapshot.json"
    write_snapshot(live, path)
    assert not check(read_snapshot(path), live)


def test_the_version_never_goes_back(published: dict) -> None:
    assert check(published | {"version": "0.2.0"}, published) == ["fact's version went back from 0.2.0 to 0.1.0"]


def _snapshot_on(ref: str) -> dict | None:
    """Return the snapshot committed on `ref`; None without git, the ref or the file (a shallow CI checkout)."""
    repo = SNAPSHOT_PATH.parent.parent
    path = SNAPSHOT_PATH.relative_to(repo).as_posix()
    try:
        shown = subprocess.run(  # noqa: S603
            ["git", "show", f"{ref}:{path}"],  # noqa: S607
            cwd=repo,
            capture_output=True,
            text=True,
            check=True,
        )
    except OSError, subprocess.CalledProcessError:
        return None
    return json.loads(shown.stdout)


def test_the_live_sdk_may_follow_the_default_branchs_snapshot() -> None:
    """A snapshot edited by hand with an SDK change, the version unmoved, still fails against the default branch's."""
    base = _snapshot_on(DEFAULT_BRANCH)
    if base is None:
        pytest.skip(f"no snapshot on {DEFAULT_BRANCH} to compare with")
    problems = refusal(base, live_snapshot())
    assert not problems, "\n".join(problems)


@pytest.mark.parametrize(
    ("before", "after", "needs"),
    [
        (
            "(label: str, *, ask: bool = True) -> None",
            "(label: str, *, ask: bool = True, writes: bool = True) -> None",
            None,
        ),
        ("(label: str) -> None", "(label: str, *, writes: bool = True) -> None", None),
        (
            "(label: str, *, ask: bool = True) -> None",
            "(label: str, *, ask: bool = True, writes: bool) -> None",
            "minor",
        ),
        ("(label: str) -> None", "(label: str, writes: bool = True) -> None", "minor"),  # positional: a call may shift
    ],
)
def test_only_keyword_parameters_with_defaults_extend_a_signature_compatibly(
    published: dict, before: str, after: str, needs: str | None
) -> None:
    published = copy.deepcopy(published)
    published["sdk"]["Agent"]["signature"] = before
    live = copy.deepcopy(published) | {"version": "0.1.1"}
    live["sdk"]["Agent"]["signature"] = after

    problems = refusal(published, live)

    assert (f"needs a {needs} bump" in problems[0]) if needs else problems == []


@pytest.mark.parametrize(
    ("after", "needs"),
    [
        ("async def (self, proposal: Proposal, *, notify: bool = False) -> ApplyResult", None),
        ("def (self, proposal: Proposal, *, notify: bool = False) -> ApplyResult", "minor"),  # no longer awaited
    ],
)
def test_a_methods_keyword_parameters_with_defaults_extend_it_compatibly(
    published: dict, after: str, needs: str | None
) -> None:
    published = copy.deepcopy(published)
    published["sdk"]["Workflow"]["members"]["apply_proposal"] = "async def (self, proposal: Proposal) -> ApplyResult"
    live = copy.deepcopy(published) | {"version": "0.1.1"}
    live["sdk"]["Workflow"]["members"]["apply_proposal"] = after

    problems = refusal(published, live)

    assert (f"needs a {needs} bump" in problems[0]) if needs else problems == []


def test_a_compatible_extension_without_moving_the_version_fails(published: dict) -> None:
    published = copy.deepcopy(published)
    published["sdk"]["Agent"]["signature"] = "(label: str) -> None"
    live = copy.deepcopy(published)
    live["sdk"]["Agent"]["signature"] = "(label: str, *, writes: bool = True) -> None"

    assert "still 0.1.0: move the patch" in refusal(published, live)[0]
    assert "still 0.1.0" in check(published, live)[0]
