# The worker never runs where the agent runs

A worker holds Temporal access for its whole namespace, and an agent beside it would share that access. So the worker runs on the host and drives the sandbox from outside, with `docker exec` or a provider's exec API; nothing of fact's credentials is inside the sandbox.

## Considered options

- A worker inside the container: the agent would share its Temporal access.
- The whole factory in compose: it needs the Docker socket, which is root on the host.

## Consequences

Platforms with no exec API and no nested containers, such as Cloud Run, cannot host a runner pool.
