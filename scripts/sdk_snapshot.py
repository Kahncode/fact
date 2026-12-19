"""
Write the SDK API snapshot to `sdk/api-snapshot.json`, sorted and stable so diffs stay small.

Run after an intended change to the public `fact.sdk` API, the schema of `.fact/project.yaml` or a schedule file, the
step or harness protocol, or the sandbox contract (the build arguments a project's Dockerfile gets, what its image must
have), once fact's version (the root `pyproject.toml`) has moved: the patch for a compatible change, the minor (before 1.0)
for a breaking one.
It refuses to write the snapshot while the version has not moved far enough: `uv run python scripts/sdk_snapshot.py`.
"""

import sys
from pathlib import Path

from fact.sdk.api_snapshot import SNAPSHOT_PATH, live_snapshot, read_snapshot, refusal, write_snapshot


def main() -> int:
    live = live_snapshot()
    if Path(SNAPSHOT_PATH).is_file() and (problems := refusal(read_snapshot(), live)):
        print("\n".join(problems), file=sys.stderr)
        return 1
    write_snapshot(live)
    print(f"Wrote {SNAPSHOT_PATH}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
