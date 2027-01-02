# fact builds its own Temporal server, for its authorizer

A runner on someone's machine may poll and complete work but must never start or stop workflows. Temporal's default
authorizer compares roles as numbers and counts polling as a write, so no configuration gives that: a runner gets
everything or nothing. fact builds the stock server with one change, an authorizer that gives the worker role only what
a runner needs.

## Consequences

- The image is ours to build and upgrade, one minor version at a time (`deploy/temporal/README.md`).
- Runners authenticate with short-lived JWTs the API issues. A private certificate authority they pin secures the
  connection.
