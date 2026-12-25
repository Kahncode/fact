"""
The demo snapshot's text, scrubbed where it is: the database's kept columns, the kept runs' artifacts, the `.fact/`.

- `scrub_database`: every text cell of the kept tables, a JSON one string by string, so it stays valid JSON.
- `copy_files`: each file copied scrubbed; one that is not UTF-8 text, or in which betterleaks finds something, is left
  out whole. Of a run's artifacts only what a visitor reads is copied: the steps' folders (logs, transcripts, changes),
  never its agent sessions, handoff note or dry-run bundles.
- `scan_bundle`: the finished bundle read again from disk, from scratch, with the same search, changing nothing.
"""

import io
import json
import shutil
import sqlite3
from collections.abc import Iterator
from contextlib import closing
from pathlib import Path
from typing import Any

from demo_snapshot_scrub import Report, Scrubber
from demo_snapshot_tables import KEPT, tables
from fact.core.text_artifacts import stored_text

LEFT_OUT_PARTS = frozenset({"sessions", "result"})  # agent session files, a dry run's git bundles
LEFT_OUT_NAMES = frozenset({"handoff.md"})
TEXT_TYPES = ("CHAR", "TEXT", "CLOB", "JSON", "")  # SQLite affinity by declared type; untyped columns too


def _text_columns(db: sqlite3.Connection, table: str) -> list[tuple[str, bool]]:
    """Each column that may hold text, and whether it holds JSON."""
    out = []
    for row in db.execute(f'PRAGMA table_info("{table}")'):
        declared = str(row[2]).upper()
        if any(t in declared for t in TEXT_TYPES if t) or declared == "":
            out.append((row[1], "JSON" in declared))
    return out


def _leaves(value: Any, out: list[str]) -> None:  # noqa: ANN401 - any JSON value
    if isinstance(value, str):
        out.append(value)
    elif isinstance(value, list):
        for item in value:
            _leaves(item, out)
    elif isinstance(value, dict):
        for item in value.values():
            _leaves(item, out)


def _rebuilt(value: Any, clean: Iterator[str]) -> Any:  # noqa: ANN401 - any JSON value
    if isinstance(value, str):
        return next(clean)
    if isinstance(value, list):
        return [_rebuilt(item, clean) for item in value]
    if isinstance(value, dict):
        return {key: _rebuilt(item, clean) for key, item in value.items()}
    return value


def _cells(db: sqlite3.Connection, table_names: list[str]) -> list[tuple[str, str, int, Any, bool, list[str]]]:
    """Each text cell: table, column, rowid, its value (parsed when JSON), whether JSON, and its strings."""
    cells = []
    for table in table_names:
        for column, declared_json in _text_columns(db, table):
            query = f'SELECT rowid, "{column}" FROM "{table}" WHERE typeof("{column}") = \'text\''  # noqa: S608
            for rowid, raw in db.execute(query):
                value: Any = raw
                is_json = declared_json
                if is_json:
                    try:
                        value = json.loads(raw)
                    except ValueError:
                        is_json = False
                strings: list[str] = []
                _leaves(value, strings)
                cells.append((table, column, rowid, value, is_json, strings))
    return cells


def scrub_database(db: sqlite3.Connection, scrubber: Scrubber, report: Report) -> None:
    cells = _cells(db, [t for t in tables(db) if t in KEPT])
    cleaned = iter(scrubber.scrub([s for *_, strings in cells for s in strings]))
    for table, column, rowid, value, is_json, strings in cells:
        done = [next(cleaned) for _ in strings]
        found = [rule for c in done for rule in c.rules]
        if not found:
            continue
        report.add(f"{table}.{column}", found)
        new = _rebuilt(value, iter(c.text for c in done))
        stored = json.dumps(new) if is_json else new
        db.execute(f'UPDATE "{table}" SET "{column}" = ? WHERE rowid = ?', (stored, rowid))  # noqa: S608


def _artifact_files(root: Path) -> list[Path]:
    return [
        p
        for p in sorted(root.rglob("*"))
        if p.is_file() and not (LEFT_OUT_PARTS & set(p.relative_to(root).parts[:2])) and p.name not in LEFT_OUT_NAMES
    ]


def run_files(artifacts: Path, run_ids: list[str]) -> list[tuple[Path, Path]]:
    """Each file a visitor reads of these runs, as (source, its path under the artifact store)."""
    found = []
    for run_id in run_ids:
        root = artifacts / "runs" / run_id
        if root.is_dir():
            found += [(p, Path("runs", run_id, *p.relative_to(root).parts)) for p in _artifact_files(root)]
    return found


def _text(source: Path) -> str:
    """Return a file's text; a compressed text artifact's decompressed, and copied plain (the store reads both)."""
    content = stored_text(source.name, source.read_bytes()).decode("utf-8")
    return io.StringIO(content, newline=None).read()  # line endings as `read_text` gives them


def copy_files(files: list[tuple[Path, Path]], target: Path, scrubber: Scrubber, report: Report) -> None:
    """Copy each (source, relative path) under `target`, scrubbed; left out whole when not text or holding a secret."""
    texts: list[tuple[Path, str]] = []
    for source, relative in files:
        try:
            texts.append((relative, _text(source)))
        except UnicodeDecodeError:
            report.left_out.append(f"{relative.as_posix()} (not UTF-8 text)")
    for (relative, _), clean in zip(texts, scrubber.scrub([t for _, t in texts]), strict=True):
        place = relative.as_posix()
        if clean.secret_rules:
            report.add(place, clean.rules)
            report.left_out.append(f"{place} (betterleaks: {', '.join(sorted(set(clean.secret_rules)))})")
            continue
        report.add(place, clean.rules)
        path = target / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(clean.text, encoding="utf-8", newline="")


def scan_bundle(bundle: Path, database: str, scrubber: Scrubber) -> Report:
    """Read the finished bundle from disk and count what the scrub would still find; it changes nothing."""
    found = Report()
    with closing(sqlite3.connect(f"{(bundle / database).as_uri()}?mode=ro", uri=True)) as db:
        cells = _cells(db, tables(db))
    strings = [(f"{table}.{column}", s) for table, column, *_, values in cells for s in values]
    for (place, _), rules in zip(strings, scrubber.findings([s for _, s in strings]), strict=True):
        found.add(place, rules)
    files = [p for p in sorted(bundle.rglob("*")) if p.is_file() and p.name != database]
    texts = []
    for path in files:
        try:
            texts.append((path.relative_to(bundle).as_posix(), path.read_text(encoding="utf-8")))
        except UnicodeDecodeError:
            found.add(path.relative_to(bundle).as_posix(), ["not UTF-8 text"])
    for (place, _), rules in zip(texts, scrubber.findings([t for _, t in texts]), strict=True):
        found.add(place, rules)
    return found


def remove(path: Path) -> None:
    shutil.rmtree(path, ignore_errors=True)
