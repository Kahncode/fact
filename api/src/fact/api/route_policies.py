"""
The route policy snapshot (`api/route-policies.json`): each route's method, path, class and policy, and a write's chat level.

`chat` is what a chat's agent gets on a route it could write through (`fact.api.auth.chat_acts`): `easy`, `consequences`,
`admin` or `never`.

Committed, so a new route or a loosened policy is a reviewed diff (`docs/spec/access.md`, Auth); the live app is
compared with it by `api/tests/test_auth.py`. The dev-only routes are in it, as the app made with the default
settings mounts them.
"""

import json
from pathlib import Path
from typing import Any

from fact.api.app import create_app
from fact.api.auth.chat_acts import act_of, level_of
from fact.api.auth.classes import AuthClass
from fact.api.auth.guard import READ_METHODS, route_classes
from fact.api.auth.mounting import route_policies
from fact.core.settings import Settings
from fastapi import FastAPI

SNAPSHOT_PATH = Path(__file__).resolve().parents[3] / "route-policies.json"
REGENERATE_COMMAND = "uv run python scripts/route_policies_snapshot.py"

Entry = dict[str, str]


def route_table(app: FastAPI) -> list[Entry]:
    """Every route of `app`, one entry per method (OPTIONS is implicit), sorted by path then method."""
    entries = [
        {
            "method": method,
            "path": ctx.path,
            "class": ", ".join(str(c) for c in route_classes(ctx.dependencies)),
            "policy": ", ".join(str(p) for p in route_policies(ctx.dependant)),
            **_chat(method, ctx),
        }
        for route in app.routes
        for ctx in route.effective_route_contexts()  # ty: ignore[missing-attribute] - FastAPI's routes have it, but `app.routes` is typed Starlette's `BaseRoute`
        for method in sorted(ctx.methods or ())
        if method != "OPTIONS"
    ]
    return sorted(entries, key=lambda e: (e["path"], e["method"]))


def _chat(method: str, ctx: Any) -> Entry:  # noqa: ANN401 - FastAPI's route context, which it does not export
    """Return the level a chat's agent has on a write route its token's class reaches; nothing for any other."""
    if method in READ_METHODS or not {AuthClass.USER, AuthClass.POOL} & set(route_classes(ctx.dependencies)):
        return {}
    (policy,) = route_policies(ctx.dependant)
    return {"chat": str(level_of(act_of(ctx.dependant), policy.needs, reachable=policy.admits_chat) or "never")}


def live_table(settings: Settings | None = None) -> list[Entry]:
    return route_table(create_app(settings))


def dump(table: list[Entry]) -> str:
    return json.dumps(table, indent=2, ensure_ascii=False) + "\n"


def write_snapshot(table: list[Entry], path: Path = SNAPSHOT_PATH) -> None:
    path.write_bytes(dump(table).encode("utf-8"))


def read_snapshot(path: Path = SNAPSHOT_PATH) -> list[Entry]:
    return json.loads(path.read_text(encoding="utf-8"))


def differences(published: list[Entry], live: list[Entry]) -> list[str]:
    """Each route whose class or policy differs, or that only one side has, as `METHOD path: before -> after`."""

    def keyed(table: list[Entry]) -> dict[str, str]:
        return {
            f"{e['method']} {e['path']}": " / ".join(filter(None, (e["class"], e["policy"], e.get("chat"))))
            for e in table
        }

    before, after = keyed(published), keyed(live)
    return [
        f"{route}: {before.get(route, 'absent')} -> {after.get(route, 'absent')}"
        for route in sorted(before.keys() | after.keys())
        if before.get(route) != after.get(route)
    ]
