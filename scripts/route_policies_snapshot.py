"""
Write each API route's method, path, class and policy to `api/route-policies.json`, sorted so diffs stay small.

Run after any intended change to a route's class or policy, or a new route:
`uv run python scripts/route_policies_snapshot.py`.
"""

from fact.api.route_policies import SNAPSHOT_PATH, live_table, write_snapshot


def main() -> None:
    write_snapshot(live_table())
    print(f"Wrote {SNAPSHOT_PATH}")


if __name__ == "__main__":
    main()
