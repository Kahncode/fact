---
status: superseded by 2026-12-19-a-version-drains-for-a-day.md
---

# Runs never move to another version

A hosted upgrade must never stop all work, and it must happen with nobody at the runner's machine. Workers start the new
version beside the old. Runs that are computing finish on the old one within a time limit; runs waiting on a person are
stopped with their handoff note, and their tasks start again on the new version.

## Considered options

- Moving a run across versions (Temporal's upgrade on continue-as-new, resuming by stage): whether newer code replays a
  run the same way is only detected on best effort, and a stage of the same name may behave differently. Restarting a
  waiting run costs little, since it holds no workspace.
- Keeping waiting runs on their version up to an age limit: versions would pile up. To revisit at 1.0.
