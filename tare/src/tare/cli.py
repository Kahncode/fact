"""
The `tare` command: `tare detect` shows the layout tare finds, `tare collect` fills the store, `tare build-site` writes
the dashboard from it.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import date
from pathlib import Path

from tare import __version__, backfill, tools
from tare.config import CONFIG_FILE, ConfigError, load
from tare.detect import detect
from tare.gitutil import GitError, is_repository, toplevel
from tare.site.build import build


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="tare", description="Measure a codebase over time, with no configuration.")
    parser.add_argument("--version", action="version", version=f"tare {__version__}")
    commands = parser.add_subparsers(dest="command", required=True)
    detected = commands.add_parser("detect", help="print the layout tare detects: languages, modules, tests, ...")
    detected.add_argument("path", nargs="?", type=Path, default=Path(), help="the tree to look at (default: here)")
    detected.add_argument("--config", type=Path, help=f"the config to apply (default: the tree's {CONFIG_FILE})")
    collect = commands.add_parser("collect", help="measure every day not stored yet, one JSON file per day")
    collect.add_argument("--repo", type=Path, default=Path(), help="the repository to measure (default: here)")
    collect.add_argument("--data", type=Path, default=Path("data"), help="the store's folder (default: ./data)")
    collect.add_argument("--since", type=date.fromisoformat, help="first day, YYYY-MM-DD (default: the first commit)")
    collect.add_argument("--until", type=date.fromisoformat, help="last day, YYYY-MM-DD (default: today, UTC)")
    collect.add_argument("--ref", default="HEAD", help="the branch measured (default: HEAD)")
    collect.add_argument("--force", action="store_true", help="measure the stored days again")
    collect.add_argument("--config", type=Path, help=f"the config to apply (default: the repository's {CONFIG_FILE})")
    site = commands.add_parser("build-site", help="write the static dashboard of the store into a folder")
    site.add_argument("--data", type=Path, default=Path("data"), help="the store's folder (default: ./data)")
    site.add_argument("--out", type=Path, default=Path("site"), help="the site's folder (default: ./site)")
    site.add_argument("--title", help="the page's title (default: the name of the repository here)")
    return parser


def _build_site(args: argparse.Namespace) -> int:
    if not args.data.is_dir():
        print(f"error: {args.data} is not a folder", file=sys.stderr)
        return 1
    title = args.title or (toplevel(Path()).name if is_repository(Path()) else "tare")
    out = build(args.data, args.out, title)
    print(f"site written to {out}")
    return 0


def _detect(args: argparse.Namespace) -> int:
    root = toplevel(args.path) if is_repository(args.path) else args.path.resolve()
    layout = detect(root, load(args.config or root / CONFIG_FILE))
    print(json.dumps(layout.as_dict(), indent=2))
    return 0


def _collect(args: argparse.Namespace) -> int:
    absent = tools.missing()
    if absent:
        for name in absent:
            print(f"error: {name} is not on PATH: install {tools.INSTALL[name]}", file=sys.stderr)
        return 2
    root = toplevel(args.repo)
    config = load(args.config or root / CONFIG_FILE)
    result = backfill.collect(
        root,
        args.data.resolve(),
        config,
        since=args.since,
        until=args.until,
        ref=args.ref,
        force=args.force,
        report=lambda day, what: print(f"{day.isoformat()}: {what}", flush=True),
    )
    print(f"{len(result.measured)} days measured, {len(result.reused)} reused from the day before")
    return 0


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        commands = {"detect": _detect, "collect": _collect, "build-site": _build_site}
        return commands[args.command](args)
    except (ConfigError, GitError, tools.ToolError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
