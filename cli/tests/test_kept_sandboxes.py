"""An installed runner's cleanup of old kept sandboxes and of its build cache, from what `docker` prints."""

import json
from datetime import UTC, datetime, timedelta

import pytest
from fact.cli.build_cache import prune_build_cache
from fact.cli.kept_sandboxes import clean_kept_sandboxes
from fact.cli.leftovers import Machine, Quiet, sweep
from fact.cli.sandbox_docker import DockerCli, DockerError
from fact.core.light_sandbox import lock_file, used_file
from fact.core.runner_home import SLOTS_SUBDIR
from fact.core.settings import Settings
from filelock import FileLock
from leftovers_fakes import record

NOW = datetime(2026, 12, 24, 12, tzinfo=UTC)
FAILED, FRESH, RESUMED, HELD, ORPHAN = "a" * 32, "b" * 32, "c" * 32, "d" * 32, "e" * 32
CHAT, OPEN_CHAT = "1" * 32, "2" * 32
LIGHT, LIGHT_HELD = "fact-light-acme.docker-01", "fact-light-acme.docker-02"
NEVER = "0001-01-01T00:00:00Z"
SHA = "3" * 40
ROOTLESS = '{"NCPU":12,"MemTotal":33285996544,"SecurityOptions":["name=seccomp,profile=builtin","name=rootless"]}'
DESKTOP = '{"NCPU":8,"MemTotal":8321499136,"OperatingSystem":"Docker Desktop","SecurityOptions":["name=cgroupns"]}'
SYSTEM = '{"NCPU":4,"MemTotal":16765788160,"OperatingSystem":"Debian GNU/Linux 13","SecurityOptions":["name=apparmor"]}'


def _ago(days: float) -> str:
    return (NOW - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%S.123456789Z")


class RecordedDocker(DockerCli):
    """Answers each `docker` command with the lines Docker prints for these containers and volumes."""

    def __init__(self, info: str = SYSTEM) -> None:
        self.info = info
        self.containers_: dict[str, str] = {}  # name -> its `docker inspect` line
        self.volumes_: dict[str, tuple[str, str]] = {}  # name -> its labels as `volume ls` prints them, its creation
        self.folders: dict[str, list[str]] = {}  # shared light container -> its session folders
        self.failing: set[str] = set()  # what Docker refuses to remove
        self.prunes: list[list[str]] = []

    def add(self, name: str, run: str, light: str, *, volume: str, days: tuple[float, float, float | None]) -> None:
        """Add a container made, started and (else running) ended so many days ago, with its volume."""
        made, started, ended = days
        times = [_ago(made), _ago(started), NEVER if ended is None else _ago(ended)]
        self.containers_[name] = "\t".join([f"/{name}", run, light, str(ended is None).lower(), *times])
        self.volumes_[volume] = (f"{run}\t\t\t{light}", _ago(made))

    def _docker(self, *args: str) -> list[str]:  # noqa: PLR0911 - one answer per command
        match args:
            case ["info", "--format", "{{json .}}"]:
                return [self.info]
            case ["ps", *_, fmt] if "{{.ID}}" in fmt:
                rows = {name: line.split("\t") for name, line in self.containers_.items()}
                return [f"{name}\t{row[1]}{row[2]}" for name, row in rows.items()]
            case ["container", "inspect", "--format", _, *names]:
                return [self.containers_[name] for name in names]
            case ["volume", "ls", *_]:
                return [f"{name}\t{labels}" for name, (labels, _) in self.volumes_.items()]
            case ["volume", "inspect", "--format", _, *names]:
                return [f"{name}\t{self.volumes_[name][1]}" for name in names]
            case ["system", "df", *_]:
                return [f"{n}\t12.3MB (virtual 2.1GB)" for n in self.containers_] + [
                    f"{n}\t1.5GB" for n in self.volumes_
                ]
            case ["rm" | "volume", *_, name]:
                return self._remove(self.containers_ if args[0] == "rm" else self.volumes_, name)
            case ["builder", "prune", "--help"]:
                return ["      --max-used-space bytes   Maximum amount of disk space allowed to keep for cache"]
            case ["builder", "prune", *flags]:
                self.prunes.append(flags)
                return ["Total:\t1.2GB"]
        return []

    def _remove(self, found: dict, name: str) -> list[str]:
        if name in self.failing:
            msg = f"cannot remove {name}"
            raise DockerError(msg)
        del found[name]
        return [name]

    def sessions(self, container: str) -> list[str]:
        return self.folders.get(container, [])

    stored_sessions = sessions


@pytest.fixture
def docker(settings: Settings) -> RecordedDocker:
    """Run containers of every age beside two shared light ones, a generation holding HELD and OPEN_CHAT."""
    docker = RecordedDocker()
    ages = {FAILED: (8, 8, 4), FRESH: (8, 8, 2), RESUMED: (8, 1, 6), HELD: (30, 30, None)}
    for run_id, days in ages.items():
        docker.add(f"fact-run-{run_id}", run_id, "", volume=f"fact-ws-{run_id}", days=days)
    docker.volumes_[f"fact-ws-{ORPHAN}"] = (f"{ORPHAN}\t\t\t", _ago(5))  # its container is gone
    docker.add("fact-run-someone", "", "", volume="fact-ws-someone", days=(90, 90, 60))  # named so, but not labeled
    docker.add(LIGHT, "", "acme/docker", volume=LIGHT, days=(9, 9, 4))
    docker.add(LIGHT_HELD, "", "acme/docker", volume=LIGHT_HELD, days=(9, 9, 4))  # stopped by a reboot
    docker.folders = {LIGHT: [CHAT], LIGHT_HELD: [CHAT, OPEN_CHAT]}
    record(settings, 3, SHA, {})
    slots = settings.data_dir / SLOTS_SUBDIR
    slots.mkdir(parents=True)
    (slots / f"3-{SHA[:12]}-acme.docker.json").write_text(json.dumps({HELD: "w1", OPEN_CHAT: "w2"}), encoding="utf-8")
    (slots / f"2-{'2' * 12}-acme.docker.json").write_text(json.dumps({FAILED: "w3"}), encoding="utf-8")  # it is gone
    return docker


def _clean(settings: Settings, docker: RecordedDocker) -> list[str]:
    lines: list[str] = []
    report = Quiet(dry_run=False, echo=lines.append)
    clean_kept_sandboxes(settings, report, docker, [f"3-{SHA[:12]}"], NOW.timestamp())
    return lines


def test_a_cleanup_pass_removes_the_labeled_sandboxes_idle_3_days_that_no_run_here_holds(
    settings: Settings, docker: RecordedDocker
) -> None:
    lines: list[str] = []
    report = Quiet(dry_run=False, echo=lines.append)
    machine = Machine(packaged=True)
    sweep(settings, machine, report, docker=docker, ask_ended=lambda _ids: {}, now=NOW.timestamp())

    kept = (FRESH, RESUMED, HELD, "someone")
    assert set(docker.containers_) == {*(f"fact-run-{r}" for r in kept), LIGHT_HELD}
    assert set(docker.volumes_) == {*(f"fact-ws-{r}" for r in kept), LIGHT_HELD}
    assert any(f"fact-run-{FAILED}" in line and "12.3MB" in line for line in lines)
    assert any(f"fact-ws-{FAILED}" in line and "1.5GB" in line for line in lines)


def test_a_shared_light_container_used_lately_or_being_started_stays(
    settings: Settings, docker: RecordedDocker
) -> None:
    with FileLock(lock_file(settings.workspaces_dir, LIGHT)):  # a session is starting in it
        _clean(settings, docker)
    assert LIGHT in docker.containers_

    used = used_file(settings.workspaces_dir, LIGHT)
    used.write_text(str((NOW - timedelta(days=1)).timestamp()), encoding="utf-8")
    _clean(settings, docker)
    assert LIGHT in docker.containers_

    used.unlink()
    _clean(settings, docker)
    assert LIGHT not in docker.containers_


def test_a_removal_that_fails_is_logged_and_tried_again_and_the_others_go_on(
    settings: Settings, docker: RecordedDocker
) -> None:
    docker.failing = {f"fact-run-{FAILED}"}

    lines = _clean(settings, docker)

    assert any(line.startswith(f"could not remove container fact-run-{FAILED}") for line in lines)
    assert f"fact-ws-{FAILED}" in docker.volumes_  # never the volume of a container that stays
    assert LIGHT not in docker.containers_
    docker.failing.clear()
    _clean(settings, docker)
    assert f"fact-ws-{FAILED}" not in docker.volumes_


def test_nothing_goes_while_the_runs_held_cannot_be_read(settings: Settings, docker: RecordedDocker) -> None:
    path = next((settings.data_dir / SLOTS_SUBDIR).glob("3-*.json"))
    path.write_text("{", encoding="utf-8")
    before = dict(docker.containers_)

    assert _clean(settings, docker)

    assert docker.containers_ == before


@pytest.mark.parametrize(("info", "prunes"), [(ROOTLESS, 2), (DESKTOP, 0), (SYSTEM, 0)])
def test_a_cleanup_pass_prunes_the_build_cache_on_rootless_docker_alone(
    settings: Settings, info: str, prunes: int
) -> None:
    docker, lines = RecordedDocker(info), list[str]()
    report = Quiet(dry_run=False, echo=lines.append)
    sweep(settings, Machine(packaged=False), report, docker=docker, ask_ended=lambda _ids: {}, now=NOW.timestamp())

    assert len(docker.prunes) == prunes
    assert sum("freed 1.2GB" in line for line in lines) == prunes


def test_a_failed_prune_is_logged_and_fails_nothing() -> None:
    class Failing(RecordedDocker):
        def _docker(self, *args: str) -> list[str]:
            if "--force" in args:
                msg = "the daemon is busy"
                raise DockerError(msg)
            return super()._docker(*args)

    lines: list[str] = []
    prune_build_cache(Quiet(dry_run=False, echo=lines.append), Failing(ROOTLESS))
    assert any("the daemon is busy" in line for line in lines)
