"""A runner's machine for `fact.cli.leftovers`: installed versions, generation records, project pins, Docker in memory."""

import json
import os
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from fact.cli import version_venvs
from fact.cli.sandbox_docker import Container, DockerCli, DockerError, Image, LabeledContainer, Volume
from fact.core import generations
from fact.core.generations import Generation
from fact.core.sandboxes import image_tag, stock_tag
from fact.core.settings import Settings

LONG_AGO = 0.0  # an mtime: made long before the grace any recent pin or version is kept for
NOW = 10 * 24 * 3600.0  # the pass's time: ten days after the epoch


@dataclass
class FakeDocker(DockerCli):
    """Docker's state in memory: what it lists, when each image was made, and whether it runs."""

    images_: list[Image] = field(default_factory=list)
    containers_: list[Container] = field(default_factory=list)
    volumes_: list[Volume] = field(default_factory=list)
    created: dict[str, float] = field(default_factory=dict)  # image ref to its creation, epoch seconds
    up: bool = True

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

    def created_images(self, prefix: str) -> list[tuple[str, datetime]]:
        refs = [i.ref for i in self.images_ if i.ref.startswith(prefix)]
        return [(ref, datetime.fromtimestamp(self.created.get(ref, LONG_AGO), UTC)) for ref in refs]

    def labeled_containers(self) -> list[LabeledContainer]:
        """Return every run's container as changed just now: none is idle (`test_kept_sandboxes.py` has those)."""
        now = datetime.fromtimestamp(NOW, UTC)
        return [
            LabeledContainer(c.name, c.run_label, "", running=True, changed=now)
            for c in self.containers_
            if c.run_label
        ]

    def volumes_created(self, names: Iterable[str]) -> dict[str, datetime]:
        return dict.fromkeys(names, datetime.fromtimestamp(NOW, UTC))

    def output(self, args: Sequence[str]) -> str:  # noqa: ARG002 - `docker info` of no rootless daemon
        return ""

    def remove_image(self, ref: str) -> None:
        self.images_ = [i for i in self.images_ if i.ref != ref]

    def remove_container(self, name: str) -> None:
        self.containers_ = [c for c in self.containers_ if c.name != name]

    def remove_volume(self, name: str) -> None:
        self.volumes_ = [v for v in self.volumes_ if v.name != name]

    @property
    def refs(self) -> set[str]:
        return {i.ref for i in self.images_}

    @property
    def volume_names(self) -> set[str]:
        return {v.name for v in self.volumes_}


def image(ref: str) -> Image:
    repository, tag = ref.rsplit(":", 1)
    return Image(repository, tag, f"sha256:{abs(hash(ref)):x}", labeled=True)


def old(path: Path) -> Path:
    os.utime(path, (LONG_AGO, LONG_AGO))
    return path


def record(settings: Settings, number: int, factory: str, projects: dict[str, str]) -> Generation:
    directory = generations.generations_dir(settings.data_dir)
    generation = Generation(id=f"{number}-{factory[:12]}", factory=factory, projects=projects)
    generations.write(directory, generation)
    return generation


def version(settings: Settings, sha: str, *, betterleaks: str, light: str) -> str:
    """Install a fake version: its venv's betterleaks `VERSION` and stock image folder; return that image's tag."""
    core = version_venvs.version_dir(settings, sha) / ".venv" / "lib" / "python3.15" / "site-packages" / "fact" / "core"
    stock = core / "stock_sandbox"
    stock.mkdir(parents=True)
    (stock / "Dockerfile").write_text(light, encoding="utf-8")
    (core / "betterleaks.py").write_text(f'VERSION = "{betterleaks}"\n', encoding="utf-8")
    return stock_tag(stock)


def project_pin(settings: Settings, project: str, sha: str, sandboxes: dict[str, str]) -> dict[str, str]:
    """Make a project pin with a Dockerfile per sandbox; return each sandbox's image tag."""
    tags = {}
    for name, dockerfile in sandboxes.items():
        folder = settings.pinned_dir / "projects" / project / sha / ".fact" / "sandboxes" / name
        folder.mkdir(parents=True)
        (folder / "Dockerfile").write_text(dockerfile, encoding="utf-8")
        tags[name] = image_tag(project, name, folder)
    return tags


def worker_log(settings: Settings, generation_id: str) -> Path:
    path = settings.data_dir / "run" / f"worker-{generation_id}-runner.log"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("started\n", encoding="utf-8")
    return path


def cache_entry(settings: Settings, relative: str) -> Path:
    path = version_venvs.cache_dir(settings) / relative
    path.mkdir(parents=True)
    return path


def built_wheel(settings: Settings, relative: str, archive_id: str) -> tuple[Path, Path]:
    """Make uv's built wheel of a commit (`sdists-v*/git/...`), linked to its unpacked wheel in `archive-v0`."""
    built = cache_entry(settings, relative)
    unpacked = cache_entry(settings, f"archive-v0/{archive_id}")
    (unpacked / "tinypkg").mkdir()
    link = built / "tinypkg-0.1-py3-none-any"
    if os.name == "nt":  # uv links with a junction there: no privilege needed, unlike a symlink
        import _winapi  # noqa: PLC0415

        _winapi.CreateJunction(str(unpacked), str(link))
    else:
        link.symlink_to(Path("../../../../archive-v0") / archive_id, target_is_directory=True)
    return built, unpacked


def ended_api(answers: dict[str, str], asked: list[list[str]]) -> object:
    """Return an httpx handler answering `POST /runner/ended-runs` with `answers` (run id to its end, ISO), now `NOW`."""
    import httpx  # noqa: PLC0415

    def handle(request: httpx.Request) -> httpx.Response:
        ids = json.loads(request.content)["run_ids"]
        asked.append(ids)
        runs = [{"run_id": i, "ended_at": answers[i]} for i in ids if i in answers]
        return httpx.Response(200, json={"now": datetime.fromtimestamp(NOW, UTC).isoformat(), "runs": runs})

    return handle
