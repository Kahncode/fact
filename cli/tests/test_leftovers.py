"""
A runner's own cleanup (`fact.cli.leftovers`): what drained versions left goes, and nothing a remaining version uses.

An installed runner holds venvs; a runner run from a checkout and the control worker hold factory pins. Each machine
here has a drained version (OLD, no record), a draining one (MID) and the current one (NEW).
"""

import subprocess
from pathlib import Path

import pytest
from fact.cli import leftovers, version_venvs
from fact.cli.leftovers import Machine, Quiet
from fact.cli.sandbox_docker import Volume
from fact.core import betterleaks
from fact.core.settings import Settings
from leftovers_fakes import (
    NOW,
    FakeDocker,
    built_wheel,
    cache_entry,
    image,
    old,
    project_pin,
    record,
    version,
    worker_log,
)

OLD, MID, NEW, BUSY = "1" * 40, "2" * 40, "3" * 40, "4" * 40
P_OLD, P_MID, P_NEW = "a" * 40, "b" * 40, "c" * 40
INSTALLED = Machine(packaged=True, runner=True, own=NEW)


def _sweep(settings: Settings, machine: Machine, docker: FakeDocker) -> list[str]:
    lines: list[str] = []
    report = Quiet(dry_run=False, echo=lines.append)
    leftovers.sweep(settings, machine, report, docker=docker, ask_ended=lambda _ids: {}, now=NOW)
    return lines


def _harness(*shas: str) -> list[Volume]:
    return [Volume(f"fact-tools-harness-{sha}", "", "harness") for sha in shas]


def _betterleaks(*versions: str) -> list[Volume]:
    return [Volume(f"fact-tools-betterleaks-{v}-linux-x64", "", "betterleaks") for v in versions]


def _projects(settings: Settings) -> dict[str, dict[str, str]]:
    """Make the project pins: the drained version's shares sandbox `box` with the draining one's, `solo` is its own."""
    shared = "FROM scratch\nLABEL box=shared\n"
    return {
        P_OLD: project_pin(settings, "acme", P_OLD, {"box": shared, "solo": "FROM scratch\nLABEL solo=1\n"}),
        P_MID: project_pin(settings, "acme", P_MID, {"box": shared}),
        P_NEW: project_pin(settings, "acme", P_NEW, {"box": "FROM scratch\nLABEL box=new\n"}),
    }


def test_an_installed_runner_keeps_only_what_its_current_and_draining_versions_use(settings: Settings) -> None:
    lights = {
        sha: version(settings, sha, betterleaks=leaks, light=f"FROM scratch\nLABEL light={n}\n")
        for sha, leaks, n in ((OLD, "0.0.1-old", 1), (MID, "0.0.2-mid", 2), (NEW, betterleaks.VERSION, 2))
    }
    old(version_venvs.version_dir(settings, OLD))
    version(settings, BUSY, betterleaks="0.0.3-busy", light="FROM scratch\n")  # being installed now: recent
    version_venvs.set_current(settings, NEW)
    record(settings, 2, MID, {"acme": P_MID})
    record(settings, 3, NEW, {"acme": P_NEW})
    tags = _projects(settings)
    old(settings.pinned_dir / "projects" / "acme" / P_OLD)
    logs = [worker_log(settings, f"1-{OLD[:12]}"), worker_log(settings, f"2-{MID[:12]}")]
    entries = {
        sha: cache_entry(settings, f"git-v2/checkouts/9e99/{sha[:7]}") for sha in (OLD, MID, NEW)
    }  # uv's checkout of each commit
    built, unpacked = built_wheel(settings, f"sdists-v11/git/5ae0/{OLD[:16]}", "aB3xYz")
    _, unpacked_mid = built_wheel(settings, f"sdists-v11/git/5ae0/{MID[:16]}", "Qr7tUv")
    staging = version_venvs.versions_dir(settings) / f"{version_venvs.STAGING_PREFIX}{'5' * 12}"
    staging.mkdir()
    installing = cache_entry(settings, "git-v2/checkouts/9e99/5555555")  # an install under way
    pypi = cache_entry(settings, "wheels-v8/pypi/httpx")  # another package's: never fact's to remove
    refs = {*lights.values(), *(t for pin in tags.values() for t in pin.values()), "fact-sandbox/other/young:1"}
    docker = FakeDocker(
        images_=[image(r) for r in refs],
        volumes_=[*_harness(OLD, MID, NEW, BUSY), *_betterleaks("0.0.1-old", "0.0.2-mid", betterleaks.VERSION)],
        created={"fact-sandbox/other/young:1": NOW - 60},  # just built, by another factory on this machine
    )

    _sweep(settings, INSTALLED, docker)

    assert {p.name for p in version_venvs.versions_dir(settings).iterdir() if not p.name.startswith(".")} == {
        MID,
        NEW,
        BUSY,
        "current",
    }
    assert sorted(p.name for p in (settings.pinned_dir / "projects" / "acme").iterdir()) == [P_MID, P_NEW]
    assert [p.exists() for p in logs] == [False, True]
    assert not entries[OLD].exists()
    assert not built.exists()
    assert not unpacked.exists()  # the wheel unpacked from the drained commit's build: nothing else links to it
    assert all(p.exists() for p in (entries[MID], entries[NEW], unpacked_mid, installing, pypi))
    assert docker.refs == refs - {lights[OLD], tags[P_OLD]["solo"]}  # `box` stays: the draining version names it
    assert docker.volume_names == {
        *(v.name for v in _harness(MID, NEW, BUSY)),
        *(v.name for v in _betterleaks("0.0.2-mid", betterleaks.VERSION)),
    }


@pytest.mark.parametrize("runner", [True, False], ids=["checkout runner", "control worker"])
def test_a_checkout_keeps_its_remaining_and_current_pins_and_the_control_worker_leaves_docker(
    settings: Settings, tmp_path: Path, *, runner: bool
) -> None:
    repo = tmp_path / "fact clone"
    subprocess.run(["git", "init", "--quiet", str(repo)], check=True)  # noqa: S603, S607 - the pins' repository
    factory = settings.pinned_dir / "factory"
    for sha in (OLD, MID, NEW, BUSY):
        (factory / sha / "core" / "src").mkdir(parents=True)
        old(factory / sha)
    (settings.pinned_dir / "current").write_text(f"{BUSY}\n", encoding="utf-8")  # `fact use` made it current
    record(settings, 2, MID, {"acme": P_MID})
    record(settings, 3, NEW, {"acme": P_NEW})
    _projects(settings)
    old(settings.pinned_dir / "projects" / "acme" / P_OLD)
    docker = FakeDocker(volumes_=_harness(OLD, MID))

    _sweep(settings, Machine(packaged=False, runner=runner, repo=repo, own=NEW), docker)

    assert sorted(p.name for p in factory.iterdir()) == [MID, NEW, BUSY]
    assert sorted(p.name for p in (settings.pinned_dir / "projects" / "acme").iterdir()) == [P_MID, P_NEW]
    assert docker.volume_names == {v.name for v in _harness(*((MID,) if runner else (OLD, MID)))}
