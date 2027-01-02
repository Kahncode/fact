# Sandboxes

A sandbox is the container a run works in. Most projects need none of their own.

## The rules

- **The sandbox.** The project's runs run in a container. When no workflow names a `sandbox` and `.fact/project.yaml`
  has no `default_sandbox`, it is fact's stock image: Ubuntu 24.04 with `git`, `git-lfs` and a compiler toolchain
  (`build-essential`), Python 3.15 and uv, Node 22 with npm, and the CLIs of Claude Code, Codex and Pi, run as the user
  `fact` (uid 1000) in `/workspace`. It is enough for most repositories, and then nothing is added. Only when a command
  of `.fact/repo.yaml` needs something it lacks (a database, a browser, another language such as Go, Rust or Java, a
  system library, pnpm or Yarn), add a sandbox of the project's own built on the stock image,
  `.fact/sandboxes/<name>/Dockerfile`, and name it with `default_sandbox: <name>` in `.fact/project.yaml`. Keep its
  first two lines, which fact fills with its stock image; install as root and end as `fact`:

  ```dockerfile
  ARG FACT_STOCK_IMAGE
  FROM ${FACT_STOCK_IMAGE}
  USER root
  RUN apt-get update \
      && apt-get install --yes --no-install-recommends postgresql \
      && rm -rf /var/lib/apt/lists/*
  USER fact
  ```

  pnpm and Yarn come with Node: `RUN corepack enable` as root is all they need. The check fails on a sandbox named
  without its folder and `Dockerfile`.

## The contract

The build arguments a sandbox's `Dockerfile` gets, and what its image must have:

```json
{
  "build_args": [
    "FACT_STOCK_IMAGE"
  ],
  "image_requires": [
    "a /workspace the user fact can write",
    "the claude CLI on PATH, when the claude-code harness runs in it",
    "the codex CLI on PATH, when the codex harness runs in it",
    "the pi CLI on PATH, when the pi harness runs in it",
    "the program git",
    "the program git-lfs",
    "the user fact (uid 1000)"
  ]
}
```
