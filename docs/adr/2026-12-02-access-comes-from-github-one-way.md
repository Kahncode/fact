# Access comes from GitHub, one way

A person's role on a project is their permission on its home repository, read from GitHub into fact's database; every check reads the database. fact never grants more than GitHub does, and has no role UI, invitations or teams. It fails closed: a role that lets someone act stops counting when it cannot be refreshed in time, so an outage locks people out rather than letting a revoked person in.

## Considered options

- Roles stored and edited in fact: a UI to build and a second list to keep in step.
- Asking GitHub on each request: rate limits, latency and outages.
- Adding collaborators on GitHub from fact: the App would need repository administration.
