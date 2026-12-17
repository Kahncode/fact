"""`fact cleanup` and what interrupted runs of fact's own Docker tests left: the old go, a running test's stay."""

from datetime import UTC, datetime

from fact.cli.removal import Report
from fact.cli.sandbox_cleanup import clean_sandboxes
from fact.cli.sandbox_docker import DockerCli
from fact.cli.sandbox_test_leftovers import clean_test_images, interrupted_runs
from fact.core.settings import Settings

NOW = datetime(2026, 12, 17, 18, 30, tzinfo=UTC)
CONTAINERS = {  # name: (run label, image, created)
    "fact-run-t-old": ("t-old", "fact-test/runner:1", "2026-12-17 16:57:18 +0100 CET"),
    "fact-run-t-new": ("t-new", "fact-test/runner:2", "2026-12-17 19:26:35 +0100 CET"),
    "fact-run-real": ("real", "fact-sandbox/acme/box:1", "2026-12-01 10:00:00 +0100 CET"),  # unknown to the database
}


class FakeDocker(DockerCli):
    """The `docker` commands cleanup runs, answered from memory as Docker prints them."""

    def __init__(self) -> None:
        self.containers_ = dict(CONTAINERS)
        self.volumes_ = {"fact-ws-t-old": "t-old", "fact-ws-t-new": "t-new", "fact-ws-real": "real"}
        self.images_ = {image: created for _, image, created in CONTAINERS.values()}

    def _docker(self, *args: str) -> list[str]:
        match args:
            case ("ps", *_):
                return ["\t".join((name, *fields)) for name, fields in self.containers_.items()]
            case ("volume", "ls", *_):
                return [f"{name}\t{run}\t\t" for name, run in self.volumes_.items()]
            case ("image", "ls", "--format", str(fmt)) if "CreatedAt" in fmt:
                return [f"{ref}\t{created}" for ref, created in self.images_.items()]
            case ("rm", *_, name):
                del self.containers_[name]
            case ("volume", "rm", name):
                del self.volumes_[name]
            case ("image", "rm", ref):
                del self.images_[ref]
        return []


def test_only_an_interrupted_test_s_leftovers_go(settings: Settings) -> None:
    docker, report = FakeDocker(), Report(dry_run=False, echo=lambda _line: None)

    clean_sandboxes(settings, report, docker, interrupted_runs(docker, NOW))
    clean_test_images(report, docker, NOW)

    assert set(docker.containers_) == {"fact-run-t-new", "fact-run-real"}
    assert set(docker.volumes_) == {"fact-ws-t-new", "fact-ws-real"}
    assert set(docker.images_) == {"fact-test/runner:2", "fact-sandbox/acme/box:1"}
    assert report.failures == 0
