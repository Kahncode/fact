# Choosing the workflow is a project hook

Which workflow a task takes is the project's decision, and projects extend fact with code rather than static configuration. It is one pure function in `.fact/hooks/route.py`. [A project's code never runs in a factory process](2026-12-04-project-code-never-runs-in-the-factory.md), so the API never imports it: it runs a short framework workflow on the project's own worker and starts the run pinned to the version that answered, so routing and running read the same `.fact/`.

## Considered options

- A long-lived workflow per project version answering queries: a lifecycle to keep for calls that take milliseconds.
- Routing inside the run, continuing as the chosen workflow: a routing error would be a failed run.
- A `Script` step in the sandbox: it needs a workspace before the workflow is known.

## Consequences

Hooks are the general pattern for project code the factory must call outside a run: a typed decorator over a pure function.
