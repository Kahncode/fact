# Projects share workflows by extending a base

Projects that work the same way copied a template, which drifted from fact's own workflows within weeks. A project names a base instead (`extends: stock`, or a repository and ref), and its `.fact/` is laid over it file by file, so one change reaches every project. `stock` is fact's own `.fact/` at the factory's version rather than `main`, so a base never runs ahead of the SDK it is loaded on.

## Consequences

A project replaces whole files; there is no appending and no subclassing. Schedules, sandboxes, `repo.yaml` and the classify paths stay the project's own.
