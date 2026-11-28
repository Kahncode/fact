"""
The OpenAPI snapshot (`api/openapi.json`) and the compatibility check against it.

A published route or field never changes: `compare` lists every difference between the snapshot and the
live schema, split into breaking ones (something removed or changed) and additions (regenerate the snapshot).
"""

import json
from dataclasses import dataclass
from pathlib import Path

from fact.api.app import create_app
from fact.core import schema_diff
from fact.core.schema_diff import Json
from fact.core.settings import Settings

SNAPSHOT_PATH = Path(__file__).resolve().parents[3] / "openapi.json"
REGENERATE_COMMAND = "uv run python scripts/openapi_snapshot.py"


@dataclass
class Differences(schema_diff.Differences):
    def report(self) -> str:
        lines: list[str] = []
        if self.breaking:
            lines.append("Breaking API changes (a published route or field never changes):")
            lines += [f"  - {item}" for item in self.breaking]
        if self.added:
            lines.append(f"API additions not in the snapshot; run `{REGENERATE_COMMAND}`:")
            lines += [f"  - {item}" for item in self.added]
        return "\n".join(lines)


def live_schema(settings: Settings | None = None) -> dict[str, Json]:
    return create_app(settings).openapi()


def dump(schema: dict[str, Json]) -> str:
    """Render the schema with sorted keys and LF endings so diffs stay small and output is stable."""
    return json.dumps(schema, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def write_snapshot(schema: dict[str, Json], path: Path = SNAPSHOT_PATH) -> None:
    path.write_bytes(dump(schema).encode("utf-8"))


def read_snapshot(path: Path = SNAPSHOT_PATH) -> dict[str, Json]:
    return json.loads(path.read_text(encoding="utf-8"))


def compare(published: Json, live: Json) -> Differences:
    """List what `live` removed or changed from `published` (breaking) and what it added."""
    found = schema_diff.compare(published, live)
    return Differences(breaking=found.breaking, added=found.added)
