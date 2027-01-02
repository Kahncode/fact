# A version drains for a day

Supersedes [Runs never move to another version](2026-11-29-runs-never-move-to-another-version.md). Runs still never
move: workers start the new version beside the old, and each run finishes on the version that started it. What changes
is that a run waiting on a person is no longer stopped at each deploy. Every run, computing or waiting, keeps its
version for 24 hours after it stopped being current. Only then is it stopped with its handoff note, and its task started
again on the current version.

The hosted factory deploys every hour. Stopping waiting runs at each deploy would restart a review left overnight many
times, and a restart is not cheap: the new run goes through implementation, checks and review again before it asks the
person.

## Considered options

- Stopping waiting runs at every deploy, computing ones after 2 hours (the previous decision): few versions at once, but
  each deploy disturbs people's reviews and long sessions.
- No limit, as a local factory does: a gate can stay open for weeks, and each version with a run keeps a worker on every
  machine.
- Deploying only while nothing waits: with several projects something always does.

## Consequences

A machine may run a day's versions side by side, one idle worker for each that still has a run. Runners must remove what
drained versions leave by themselves, or their disks fill.
