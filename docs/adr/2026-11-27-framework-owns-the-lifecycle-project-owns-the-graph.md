# The framework owns the lifecycle, the project owns the graph

Agents write most workflow code, and an agent wiring a run's lifecycle by hand can skip part of it or get it wrong, as an activity awaited with no heartbeat showed. So `fact.sdk` owns the mechanics: activities, step records, usage, limits, gates and their notifications, workspaces, pushes, merges, stops, handoff and versions. The project owns its process: steps, order, loops, prompts, commands, models, gate placement and PR text. Project code never uses Temporal directly.

## Consequences

A project gives up Temporal's full freedom for workflows that are correct by default. The public names of `fact.sdk` are a contract, checked by a snapshot.
