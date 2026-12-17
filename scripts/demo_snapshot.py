"""
Make a demo bundle: a scrubbed, static snapshot of one project of a factory, for `demo.sofact.dev`.

`uv run python scripts/demo_snapshot.py --data-dir <factory data> --project fact --at 2026-12-13T05:30:00Z
--edits scripts/demo_edits.yaml --out <bundle>` (`docs/spec/demo.md`, The demo; `docs/guides/deploy-demo.md`, Deploy the
demo). It runs beside the running factory and never writes its data folder: the database is copied through a read-only
connection with SQLite's backup API, and everything after works on the copy, in a folder beside `--out`:

1. keep the listed tables and columns of the project alone, empty and name every other table (`demo_snapshot_tables`);
2. put it at the moment `--at` (`demo_snapshot_moment`);
3. apply the edits file, then remove the days with no activity at all (`demo_snapshot_edits`);
4. scrub every kept text and the kept runs' artifacts (`demo_snapshot_scrub`, `demo_snapshot_files`), copying the
   project's `.fact/` beside them, then scan the finished bundle again from disk: any finding deletes it and exits 1.

It prints what it did and what the scrub found, counted per rule and place, never a value. Look at the result in the
local preview (`python -m fact.api.demo --bundle <bundle>`) before uploading it: what is published cannot be recalled.
"""

import argparse
import getpass
import os
import platform
import sqlite3
import sys
import tempfile
from collections.abc import Callable
from contextlib import closing
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from demo_snapshot_edits import EDITS, leave_out, load_edits, remove_idle_days, stage
from demo_snapshot_files import copy_files, remove, run_files, scan_bundle, scrub_database
from demo_snapshot_moment import apply_moment, recompute_totals, record_merges, word_gates
from demo_snapshot_scrub import Report, Scrubber, held_from_env
from demo_snapshot_tables import SnapshotError, copy_database, keep_project
from fact.api.demo.bundle import ARTIFACTS, DATABASE, HOME, Manifest, write_manifest
from fact.core import betterleaks, secrets
from fact.core.models import Project, Run
from fact.core.release_download import tools_dir
from fact.core.settings import REPO_ROOT
from sqlalchemy import URL, create_engine, select
from sqlalchemy.orm import Session


@dataclass
class Options:
    data_dir: Path
    project: str
    at: datetime
    edits: Path
    out: Path
    env_file: Path | None = None  # the factory's `.env`, whose values are scrubbed
    fact_dir: Path | None = None  # the project's `.fact/`; default: its checkout's, as the factory records it
    user: str | None = field(default_factory=getpass.getuser)
    machine: str | None = field(default_factory=platform.node)
    home: Path = field(default_factory=Path.home)


@dataclass
class Outcome:
    emptied: list[str]
    counts: dict[str, int]
    idle_days: list[str]
    scrubbed: Report


def _find_betterleaks(data_dir: Path) -> Path:
    """Find the pinned betterleaks, installed ahead: never downloaded here, and never into the factory's data folder."""
    platform = betterleaks.host_platform()
    name = "betterleaks.exe" if platform.startswith("windows") else "betterleaks"
    for root in (betterleaks.PREINSTALLED, data_dir / "tools", tools_dir()):
        if (path := betterleaks.install_dir(root, platform) / name).is_file():
            return path
    msg = "betterleaks is not installed: run `uv run --no-project python -I scripts/install_tools.py` once"
    raise SnapshotError(msg)


def _check(options: Options) -> None:
    if options.out.exists():
        msg = f"{options.out} exists: the bundle goes to a new folder"
        raise SnapshotError(msg)
    if options.out.resolve().is_relative_to(options.data_dir.resolve()):
        msg = "the bundle never goes inside the factory's data folder"
        raise SnapshotError(msg)


def _fact_dir(options: Options, recorded: str | None) -> Path:
    if options.fact_dir is not None:
        return options.fact_dir
    if recorded is None:
        msg = f"the factory records no checkout for {options.project}: name its `.fact/` with --fact-dir"
        raise SnapshotError(msg)
    path = Path(recorded).expanduser()
    return (path if path.is_absolute() else REPO_ROOT / path) / ".fact"


def _edit(database: Path, options: Options) -> tuple[dict[str, int], list[str]]:
    edits = load_edits(options.edits)
    engine = create_engine(URL.create("sqlite", database=database.as_posix()))
    try:
        with Session(engine) as session, session.begin():
            counts = apply_moment(session, options.at)
            session.flush()
            counts["runs left out"] = leave_out(session, edits.leave_out)
            project_id = session.scalars(select(Project.id)).one()
            counts["runs staged"] = len([stage(session, project_id, s, options.at) for s in edits.stage])
            session.flush()
            counts["gates worded as today's"] = word_gates(session)
            counts["merges recorded as auto merged"] = record_merges(session)
            recompute_totals(session)
    finally:
        engine.dispose()
    with closing(sqlite3.connect(database)) as db, db:
        idle = remove_idle_days(db, options.at)
    return counts, [d.isoformat() for d in idle]


def _build(work: Path, options: Options, scrubber: Scrubber) -> Outcome:
    database = work / DATABASE
    copy_database(options.data_dir / DATABASE, database)
    with closing(sqlite3.connect(database)) as db, db:
        recorded = db.execute("SELECT path FROM projects WHERE name = ?", (options.project,)).fetchone()
        emptied = keep_project(db, options.project)
    fact_dir = _fact_dir(options, recorded[0] if recorded else None)
    counts, idle = _edit(database, options)
    report = Report()
    with closing(sqlite3.connect(database)) as db:
        with db:
            scrub_database(db, scrubber, report)
            run_ids = [run_id for (run_id,) in db.execute(f"SELECT id FROM {Run.__tablename__}")]  # noqa: S608
        db.execute("VACUUM")  # nothing deleted stays in the file's free pages
    copy_files(run_files(options.data_dir / ARTIFACTS, run_ids), work / ARTIFACTS, scrubber, report)
    fact_files = [
        (p, Path(".fact", *p.relative_to(fact_dir).parts)) for p in sorted(fact_dir.rglob("*")) if p.is_file()
    ]
    copy_files(fact_files, work / HOME, scrubber, report)
    write_manifest(work, Manifest(project=options.project, at=options.at))
    return Outcome(emptied, counts, idle, report)


def _final_scan(work: Path, scrubber: Scrubber) -> None:
    found = scan_bundle(work, DATABASE, scrubber)
    if found.by_rule:
        lines = "\n".join(found.lines())
        msg = f"the finished bundle still holds what the scrub looks for, so it was deleted:\n{lines}"
        raise SnapshotError(msg)


def make_bundle(options: Options, *, after_scrub: Callable[[Path], None] | None = None) -> Outcome:
    """
    Write the bundle at `options.out`, or raise `SnapshotError` leaving none; `after_scrub` sees it before the scan.

    The final scan reads the work folder before it is renamed to `options.out`, so a bundle there has passed it.
    """
    _check(options)
    secrets.use_binary(_find_betterleaks(options.data_dir))
    held = held_from_env(options.env_file)
    scrubber = Scrubber(
        home=options.home, data_dir=options.data_dir, user=_user(options), held=held, machine=options.machine
    )
    options.out.parent.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix=f".{options.out.name}-", dir=options.out.parent))
    try:
        outcome = _build(work, options, scrubber)
        if after_scrub is not None:
            after_scrub(work)
        _final_scan(work, scrubber)  # before the rename: only a scanned bundle reaches `--out`
        work.rename(options.out)
    except secrets.SecretsError as exc:
        remove(work)
        msg = f"betterleaks failed, so no bundle was written: {exc}"
        raise SnapshotError(msg) from exc
    except BaseException:
        remove(work)
        raise
    return outcome


def _user(options: Options) -> str | None:
    """Return the OS user name to scrub, unless it is a word of the project's own names, which it would mangle."""
    if options.user and options.user.lower() == options.project.lower():
        print("warning: the user name is the project's name; it is not scrubbed", file=sys.stderr)
        return None
    return options.user


def _print(outcome: Outcome, out: Path) -> None:
    print(f"wrote {out}")
    print(f"tables emptied: {', '.join(outcome.emptied) or 'none'}")
    for what, n in outcome.counts.items():
        print(f"{what}: {n}")
    print(f"days with no activity removed: {', '.join(outcome.idle_days) or 'none'}")
    print("scrubbed:" if outcome.scrubbed.by_rule or outcome.scrubbed.left_out else "scrubbed: nothing found")
    for line in outcome.scrubbed.lines():
        print(line)


def _moment(text: str) -> datetime:
    value = datetime.fromisoformat(text)
    if value.tzinfo is None:
        msg = "--at needs a time zone, such as 2026-12-13T05:30:00Z"
        raise argparse.ArgumentTypeError(msg)
    return value.astimezone(UTC)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.strip().splitlines()[0])
    parser.add_argument("--data-dir", type=Path, required=True, help="the factory's data folder, read only")
    parser.add_argument("--project", required=True)
    parser.add_argument("--at", type=_moment, required=True, help="the moment, such as 2026-12-13T05:30:00Z")
    parser.add_argument("--edits", type=Path, default=EDITS)
    parser.add_argument("--out", type=Path, required=True, help="the bundle's folder, which must not exist")
    parser.add_argument("--env-file", type=Path, default=REPO_ROOT / ".env", help="the factory's .env (scrubbed)")
    parser.add_argument("--fact-dir", type=Path, help="the project's .fact/ (default: its recorded checkout's)")
    parser.add_argument("--user", default=os.environ.get("USER") or getpass.getuser(), help="the OS user to scrub")
    args = parser.parse_args()
    options = Options(
        data_dir=args.data_dir.expanduser(), project=args.project, at=args.at, edits=args.edits,
        out=args.out.expanduser(), env_file=args.env_file, fact_dir=args.fact_dir, user=args.user,
    )  # fmt: skip
    try:
        outcome = make_bundle(options)
    except SnapshotError as exc:
        print(f"error: {exc}", file=sys.stderr)
        sys.exit(1)
    _print(outcome, options.out)


if __name__ == "__main__":
    main()
