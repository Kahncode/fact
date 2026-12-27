"""
`fact cleanup` while the factory is off: it starts Temporal itself to ask about old versions, and stops it at the end.

Needs the `temporal` CLI (dev server): the time-skipping test server takes no `--db-filename`. The database holds no run:
which versions runs keep is `test_drainage.py`'s (a real server, in memory) and what cleanup does about it
`test_cleanup.py`'s. What only a server of its own shows is here: cleanup reaches it, on the factory's database.
"""

import asyncio
import shutil
import subprocess
from pathlib import Path

import pytest
import temporal_server
from fact.cli import dev_setup
from fact.cli.cleanup import run_cleanup
from fact.cli.dev import run_dir
from fact.cli.dev_lock import LOCK_NAME, DevLock
from fact.cli.removal import Report
from fact.core import generations
from fact.core.generations import Generation
from fact.core.settings import Settings

OLD, CURRENT = (
    Generation(f"{n}-{str(n) * 12}", str(n) * 40, {"fact": str(n) * 40}, {"fact": f"config{n}"}) for n in (1, 2)
)


# Temporal syncs each of its commits to the disk, about 0.1 s each on CI's Windows runner; this database is only copied
NO_SYNC = ["--sqlite-pragma", "synchronous=OFF", "--sqlite-pragma", "journal_mode=MEMORY"]


@pytest.fixture(scope="module")
def temporal_db(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Build, once per module, the `temporal.db` a server leaves; its server has ended on return."""
    db_path = tmp_path_factory.mktemp("temporal") / "temporal.db"

    async def start_and_stop() -> None:
        async with await temporal_server.start_local(dev_server_extra_args=["--db-filename", str(db_path), *NO_SYNC]):
            pass

    asyncio.run(start_and_stop())
    return db_path


@pytest.fixture
def source(tmp_path: Path) -> Path:
    repo = tmp_path / "source"
    subprocess.run(["git", "init", str(repo)], check=True, capture_output=True)  # noqa: S603, S607
    return repo


@pytest.fixture
def stopped(settings: Settings) -> Settings:
    """Make a stopped factory's data folder: a `temporal.db`, and two generations, each with its project pin."""
    for generation in (OLD, CURRENT):
        generations.write(generations.generations_dir(settings.data_dir), generation)
        (settings.pinned_dir / "projects" / "fact" / generation.projects["fact"]).mkdir(parents=True)
    settings.temporal_db_path.touch()
    return settings


def _kept(settings: Settings) -> list[str]:
    return [g.id for g in generations.all_generations(generations.generations_dir(settings.data_dir))]


def _files(settings: Settings) -> dict[Path, int]:
    return {p: p.stat().st_mtime_ns for p in settings.data_dir.rglob("*")}


@pytest.fixture
def _startable(stopped: Settings, temporal_db: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Give the stopped factory a database a server left, and cleanup the tests' pinned `temporal` to open it."""
    shutil.copyfile(temporal_db, stopped.temporal_db_path)
    server = temporal_server.dev_server()
    monkeypatch.setattr(shutil, "which", lambda _name: server)


@pytest.mark.usefixtures("_startable")
def test_a_dry_run_asks_a_temporal_of_its_own_and_changes_nothing(stopped: Settings, source: Path) -> None:
    before = _files(stopped)
    said: list[str] = []  # what cleanup says, so a failure shows why it kept or removed each
    dry = Report(dry_run=True, echo=said.append)

    run_cleanup(stopped, dry, None, repo=source)

    assert f"generation record {OLD.id}" in dry.removed, said  # kept when no Temporal answers
    assert _files(stopped) == before  # its server ran on a copy of the database


@pytest.mark.usefixtures("_startable")
def test_a_stopped_factory_s_drained_version_goes_once_its_own_database_is_asked(
    stopped: Settings, source: Path
) -> None:
    before = stopped.temporal_db_path.read_bytes()
    said: list[str] = []  # what cleanup says, so a failure shows why it kept or removed each
    report = Report(dry_run=False, echo=said.append)

    run_cleanup(stopped, report, None, repo=source)

    assert report.failures == 0, said
    assert _kept(stopped) == [CURRENT.id], said
    assert {p.name for p in (stopped.pinned_dir / "projects" / "fact").iterdir()} == {"2" * 40}
    assert stopped.temporal_db_path.read_bytes() != before  # its server ran on the factory's own database
    assert run_dir(stopped).records() == {}  # its server has ended
    assert not DevLock(stopped.data_dir / LOCK_NAME).held()


def test_every_old_version_stays_when_temporal_cannot_be_started(
    stopped: Settings, source: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(shutil, "which", lambda _name: None)
    monkeypatch.setattr(dev_setup, "tools_dir", lambda: source / "no-tools")
    lines: list[str] = []

    run_cleanup(stopped, Report(dry_run=False, echo=lines.append), None, repo=source)

    assert _kept(stopped) == [OLD.id, CURRENT.id]
    assert any("`temporal` is not on PATH" in line for line in lines)
