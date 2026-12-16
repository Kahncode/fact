# Runs are pinned to the version they started on

Workflows change often, and changing one can break the replay of runs already going. A run finishes on the version it started on, and Temporal enforces it: each project's workflows run under a Worker Deployment with the `PINNED` behaviour, one deployment per project so each home repository moves on its own. fact therefore needs no version routing of its own.

## Consequences

Workers of an old version stay up until its runs end, so upgrades are built around draining versions ([runs never move](2026-11-29-runs-never-move-to-another-version.md)).
