# The local factory in Docker, on Postgres

Idea, 30 Nov 2026; not planned. One file per idea in `docs/spec/ideas/`; nothing here is a decision.

Run the pinned local factory as containers, the way the Supabase CLI runs its stack: Postgres, Temporal, the API and one
worker container per generation, all from images. The CLI becomes a thin Docker client. It reverses one point of the
Docker sandbox decision (`16-decisions.md`, 28 Nov 2026), which rejected "the whole factory in compose" because it
needs the Docker socket; "later, if wanted" is this.

## What it removes

| Today (host processes)                                                                          | In Docker                                                                                          |
| ----------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------- |
| `fact use`: a worktree at `pinned/factory/<sha>`, LFS, `uv sync`, `pnpm build`                  | An image `fact:<sha>`; ideally CI builds and pushes one per `main` commit, so a pin is a `docker pull` |
| A generation is a process from its pin's `.venv`, recorded in `<data_dir>/run/`                  | A generation is a container from its image, labelled with its id                                   |
| Adoption, stop files, the `relaunch` launcher, processes outliving `fact dev`                    | Containers outlive the CLI by default; stopping one is `docker stop`                               |
| `fact cleanup` of pins, `.trash-` leftovers, `git worktree prune`                                | `docker image prune` by label                                                                      |
| Temporal CLI, Python 3.15, Node and pnpm on the host                                             | Docker alone, which the `docker` pool already needs                                                |
| Windows-only failures (drive letters in URLs, read-only git objects, junctions), keep-awake      | Linux wherever the factory runs                                                                    |
| A local factory unlike the hosted one (`19-cloud.md`: Railway services from one image)           | The same images locally and hosted                                                                 |

Draining (Temporal versions, `DRAINED`, `--follow`, breaking upgrades) is unchanged: only starting, finding and stopping
a worker moves from processes to containers.

## What it costs

- **The Docker socket.** Workers start sandbox containers, so a worker container mounts `/var/run/docker.sock`, root on
  the host in effect. Common locally (Supabase CLI, Testcontainers), but a decision to record.
- **The `local` pool loses the host.** `LocalRunner` would run inside the worker container. Fact's own project runs on
  `docker` and does not care; a project needing host toolchains (Windows C++ builds, consoles, engines) does. Keep an
  optional host-native runner worker a pool can point at, as the hosted control/runner split already plans.
- **Developing fact itself stays on the host.** A Windows source tree bind-mounted into Linux containers is slow for
  `uv sync`, `node_modules` and git. The pinned factory runs from images and needs no bind mount; plain `fact dev` and
  the tests keep running from source (or WSL). Today there is no such cost: the `docker` pool mounts only the run's
  named volume, and the clone lives inside Docker's VM.
- **Credentials and usage.** The runner reads its account's usage (the API no longer does, #113); a runner container
  takes `CLAUDE_CODE_OAUTH_TOKEN` (already in `.env` for sandboxes) or a mounted credentials folder; `.env` becomes
  `env_file`.
- **Size.** It replaces most of `fact.cli` (generations, relaunch, shutdown, adoption, follow's restart) and the
  matching parts of `AGENTS.md`. Milestone-sized; best next to M5, which needs the images anyway.

## SQLite out

SQLite simplifies the tests (no server, a file per test), not the factory: fact already carries both backends (the
`pool_locks` row and the Postgres advisory lock in `pool_advisory`, migrations on both, CI's `postgres` job). With
Postgres a compose service, the factory would run on Postgres only, locally as hosted, and the SQLite runtime path
would go. The tests are the cost: every `uv run pytest` would need a server, including fact's own sandbox runs, which
would need a Postgres sidecar for `Checks`. Design that first; keeping SQLite as a test-only backend is a transition,
not an end state.

## Order, if taken up

1. The factory in Docker: per-SHA images built by CI, generations as containers, Postgres and Temporal (on Postgres) as
   services, the CLI as a Docker client, an optional host runner for `local` pools; a decision entry replacing the
   rejected "whole factory in compose".
2. SQLite out, once sandboxes can give test runs a Postgres.

The Windows CI job would then cover only the CLI and the host runner, not the whole suite.
