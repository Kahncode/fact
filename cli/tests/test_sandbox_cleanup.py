"""`fact cleanup` and `fact reset` in Docker: only fact's images, containers and volumes go, and only when nothing needs them."""

import pytest
from fact.cli.removal import Report
from fact.cli.sandbox_cleanup import clean_sandboxes, reset_sandboxes
from fact.cli.sandbox_docker import Container, DockerCli, DockerError, Image, Volume
from fact.core import betterleaks
from fact.core.sandboxes import image_tag
from fact.core.settings import Settings

OLD, NEW = "1" * 40, "2" * 40
OTHERS = {"fact-sandbox/acme/box:unlabeled", "acme/retagged:1", "sha256:c41d"}  # not fact's: never removed


class FakeDocker(DockerCli):
    """Docker's state in memory: what it lists and what was removed."""

    def __init__(self, images: list[Image], containers: list[Container], volumes: list[Volume]) -> None:
        self.images_, self.containers_, self.volumes_ = images, containers, volumes
        self.up = True
        self.mounted: set[str] = set()

    def check(self) -> None:
        if not self.up:
            msg = "Cannot connect to the Docker daemon"
            raise DockerError(msg)

    def images(self) -> list[Image]:
        return list(self.images_)

    def containers(self) -> list[Container]:
        return list(self.containers_)

    def volumes(self) -> list[Volume]:
        return list(self.volumes_)

    def mounted_volumes(self) -> set[str]:
        return set(self.mounted)

    def remove_image(self, ref: str) -> None:
        self.images_ = [i for i in self.images_ if i.ref != ref]

    def remove_container(self, name: str) -> None:
        self.containers_ = [c for c in self.containers_ if c.name != name]

    def remove_volume(self, name: str) -> None:
        self.volumes_ = [v for v in self.volumes_ if v.name != name]


def _pin(settings: Settings, sha: str, dockerfile: str) -> str:
    """Make a project pin with one sandbox `box`; return its image tag."""
    folder = settings.pinned_dir / "projects" / "Acme" / sha / ".fact" / "sandboxes" / "box"
    folder.mkdir(parents=True)
    (folder / "Dockerfile").write_text(dockerfile, encoding="utf-8")
    return image_tag("Acme", "box", folder)


def _image(ref: str, *, labeled: bool = True) -> Image:
    repository, tag = ref.rsplit(":", 1)
    return Image(repository, tag, f"sha256:{abs(hash(ref)):x}", labeled)


CHILD = Image("<none>", "<none>", "sha256:c41d", labeled=True)  # built `FROM` a sandbox by someone: inherits the label


@pytest.fixture
def tags(settings: Settings) -> tuple[str, str]:
    return _pin(settings, OLD, "FROM scratch\n"), _pin(settings, NEW, "FROM scratch\nLABEL v=2\n")


@pytest.fixture
def docker(tags: tuple[str, str]) -> FakeDocker:
    old, new = tags
    return FakeDocker(
        images=[
            _image(old),
            _image(new),
            _image("fact-sandbox/acme/box:gone"),  # its version was removed long ago
            _image("ubuntu:24.04", labeled=False),
            _image("someone/fact-sandbox:1", labeled=False),
            _image("fact-sandbox/acme/box:unlabeled", labeled=False),
            _image("acme/retagged:1"),  # a fact image tagged again by someone: it carries the label
            CHILD,
        ],
        containers=[
            Container("fact-run-old", "old", "fact-sandbox/acme/box:gone"),
            Container("fact-run-open", "open", "fact-sandbox/acme/box:gone"),
            Container("postgres", "", "postgres:17"),
            Container("my-fact-run-old", "", "ubuntu:24.04"),
            Container("hand-made", "", "acme/retagged:1"),
        ],
        volumes=[Volume("fact-ws-old", "old"), Volume("fact-ws-open", "open"), Volume("pgdata", "")],
    )


def _report(*, dry_run: bool = False, removed: list[str] | None = None) -> tuple[Report, list[str]]:
    lines: list[str] = []
    report = Report(dry_run=dry_run, echo=lines.append)
    report.removed += removed or []
    return report, lines


def _refs(docker: FakeDocker) -> set[str]:
    return {i.ref for i in docker.images_}


def test_cleanup_removes_the_images_of_removed_versions_and_keeps_the_current_ones(
    settings: Settings, tags: tuple[str, str], docker: FakeDocker
) -> None:
    old, new = tags
    before = FakeDocker([], list(docker.containers_), list(docker.volumes_))
    report, _ = _report(removed=[f"pinned/projects/Acme/{OLD}"])  # the pin cleanup removed just before

    clean_sandboxes(settings, report, docker, ended={})

    assert _refs(docker) == {new, "fact-sandbox/acme/box:gone", "ubuntu:24.04", "someone/fact-sandbox:1", *OTHERS}
    assert old not in _refs(docker)  # `:gone` stays: a container still uses it
    assert docker.containers_ == before.containers_  # no run ended: no container goes
    assert docker.volumes_ == before.volumes_


def test_cleanup_removes_the_sandbox_of_an_ended_run_and_keeps_the_open_one(
    settings: Settings, tags: tuple[str, str], docker: FakeDocker
) -> None:
    _, new = tags
    report, _ = _report(removed=[f"pinned/projects/Acme/{OLD}"])

    clean_sandboxes(settings, report, docker, ended={"old": "run old has ended"})

    assert [c.name for c in docker.containers_] == ["fact-run-open", "postgres", "my-fact-run-old", "hand-made"]
    assert [v.name for v in docker.volumes_] == ["fact-ws-open", "pgdata"]
    assert _refs(docker) == {new, "fact-sandbox/acme/box:gone", "ubuntu:24.04", "someone/fact-sandbox:1", *OTHERS}


def test_reset_removes_every_sandbox_of_fact_and_nothing_else(docker: FakeDocker) -> None:
    report, _ = _report()

    reset_sandboxes(report, docker)

    assert _refs(docker) == {"ubuntu:24.04", "someone/fact-sandbox:1", *OTHERS}
    assert [c.name for c in docker.containers_] == ["postgres", "my-fact-run-old", "hand-made"]
    assert [v.name for v in docker.volumes_] == ["pgdata"]


def test_dry_run_lists_what_would_go_and_removes_nothing(
    settings: Settings, tags: tuple[str, str], docker: FakeDocker
) -> None:
    report, lines = _report(dry_run=True, removed=[f"pinned/projects/Acme/{OLD}"])

    clean_sandboxes(settings, report, docker, ended={"old": "ended"})

    assert "would remove container fact-run-old: ended" in lines
    assert any(line.startswith(f"would remove sandbox image {tags[0]}") for line in lines)
    assert (len(docker.images_), len(docker.containers_), len(docker.volumes_)) == (8, 5, 3)


def test_without_docker_the_sandbox_part_is_skipped_and_said(settings: Settings, docker: FakeDocker) -> None:
    docker.up = False
    report, lines = _report()

    clean_sandboxes(settings, report, docker, ended={"old": "ended"})
    reset_sandboxes(report, docker)

    assert report.failures == 0
    assert [line.split(" (")[0] for line in lines] == ["sandbox cleanup skipped: Docker is not available"] * 2


def test_a_pin_without_sandboxes_names_no_image(settings: Settings) -> None:
    (settings.pinned_dir / "projects" / "Acme" / OLD).mkdir(parents=True)
    docker = FakeDocker([_image("fact-sandbox/acme/box:abc")], [], [])

    clean_sandboxes(settings, _report()[0], docker, ended={})

    assert docker.images_ == []


def test_cleanup_removes_the_harness_volume_no_factory_pin_names_and_keeps_the_pinned_one(settings: Settings) -> None:
    for sha in (OLD, NEW):
        (settings.pinned_dir / "factory" / sha).mkdir(parents=True)
    harness = [Volume(f"fact-tools-harness-{sha}", "") for sha in (OLD, NEW, "3" * 40)]
    docker = FakeDocker([], [], [*harness, Volume("pgdata", "")])
    report, lines = _report(dry_run=True, removed=[f"pinned/factory/{OLD}"])  # the pin cleanup removed just before

    clean_sandboxes(settings, report, docker, ended={})

    assert f"would remove harness volume fact-tools-harness-{OLD}: no remaining factory pin is its version" in lines
    assert [v.name for v in docker.volumes_] == [*(v.name for v in harness), "pgdata"]  # a dry run removes nothing

    clean_sandboxes(settings, _report(removed=[f"pinned/factory/{OLD}"])[0], docker, ended={})

    assert [v.name for v in docker.volumes_] == [f"fact-tools-harness-{NEW}", "pgdata"]


def _factory_pin(settings: Settings, sha: str, version: str) -> None:
    """Make a factory pin whose `fact.core.betterleaks` pins `version`."""
    module = settings.pinned_dir / "factory" / sha / "core" / "src" / "fact" / "core" / "betterleaks.py"
    module.parent.mkdir(parents=True)
    module.write_text(f'"""Pinned."""\n\nVERSION = "{version}"\n', encoding="utf-8")


def test_cleanup_removes_the_betterleaks_volumes_of_versions_no_factory_pin_pins(settings: Settings) -> None:
    _factory_pin(settings, OLD, "0.9.0")
    _factory_pin(settings, NEW, "1.0.0")
    (settings.pinned_dir / "factory" / ("3" * 40)).mkdir(parents=True)  # from before betterleaks was pinned: names none
    named = ["0.9.0-linux-x64", "1.0.0-linux-arm64", f"{betterleaks.VERSION}-linux-x64", "0.8.0-linux-x64"]
    volumes = [Volume(f"fact-tools-betterleaks-{v}", "", "betterleaks") for v in named]
    docker = FakeDocker([], [], [*volumes, Volume("pgdata", "")])
    report, lines = _report(removed=[f"pinned/factory/{OLD}"])  # the pin cleanup removed just before

    clean_sandboxes(settings, report, docker, ended={})

    assert "removed betterleaks volume fact-tools-betterleaks-0.8.0-linux-x64" in " ".join(lines)
    assert [v.name for v in docker.volumes_] == [
        "fact-tools-betterleaks-1.0.0-linux-arm64",
        f"fact-tools-betterleaks-{betterleaks.VERSION}-linux-x64",  # this checkout's
        "pgdata",
    ]


def test_reset_removes_every_tools_and_repository_cache_volume(docker: FakeDocker) -> None:
    docker.volumes_ += [
        Volume(f"fact-tools-harness-{OLD}", "", "harness"),
        Volume("fact-tools-betterleaks-1.0.0-linux-x64", "", "betterleaks"),
        Volume("renamed", "", "betterleaks"),
        Volume("fact-repos-acme.box-1", "", repos_label="true"),
        Volume("fact-repos-acme.box-2", "", repos_label="true"),
        Volume("fact-repos-someone", ""),  # the name, without fact's label: not fact's
    ]
    docker.mounted = {"fact-repos-acme.box-2"}

    reset_sandboxes(_report()[0], docker)

    assert [v.name for v in docker.volumes_] == ["pgdata", "fact-repos-someone"]


def test_cleanup_lists_the_repository_caches_no_container_mounts_and_no_open_run_uses(settings: Settings) -> None:
    unused, mounted, busy = (
        Volume("fact-repos-acme.box-1", "", repos_label="true"),
        Volume("fact-repos-acme.box-2", "", repos_label="true"),
        Volume("fact-repos-busy.box-1", "", repos_label="true"),  # refreshed, its container not started yet
    )
    volumes = [unused, mounted, busy, Volume("fact-repos-someone", ""), Volume("pgdata", "")]
    docker = FakeDocker([], [], list(volumes))
    docker.mounted = {mounted.name, "pgdata"}
    report, lines = _report(dry_run=True)

    clean_sandboxes(settings, report, docker, ended={}, open_projects=lambda: {"busy"})

    listed = [line for line in lines if line.startswith("would remove")]
    assert listed == [
        (
            f"would remove repository cache volume {unused.name}: no container mounts it and no open run uses it: "
            "the next run fills it again"
        )
    ]
    assert docker.volumes_ == volumes

    clean_sandboxes(settings, _report()[0], docker, ended={}, open_projects=lambda: {"busy"})

    assert docker.volumes_ == volumes[1:]
