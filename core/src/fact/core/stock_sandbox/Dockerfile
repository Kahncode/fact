# fact's stock image (docs/spec/sandboxes.md, The stock image): the sandbox of every workflow whose project names none,
# of every light workspace (planning, onboarding, AI edit) whatever the project's own sandboxes are, and the image a
# project's own sandbox builds on (`ARG FACT_STOCK_IMAGE` then `FROM ${FACT_STOCK_IMAGE}`: fact.core.sandboxes).
# git and git-lfs for the clones (a light run's from the runner's repository cache, mounted read-only at /repos; fact
# fills it in a container of its own from this image, which gives the volume /repos' owner the first time), a compiler
# toolchain (build-essential) for the packages a repository installs, Node and the CLIs of the harnesses fact ships
# (Claude Code, Codex, Pi) for the agent sessions, Python and uv for a repository's commands and onboarding's scripts
# (`uvx ... fact-scaffold`, `fact-check`). No database, browser or other language: a project that needs one adds it in
# its own image. The worker runs everything as `fact` (uid 1000) in /workspace, a Docker volume.
# Nothing is pinned but the major versions of Ubuntu, Node and Python: each build takes the latest uv, harness CLIs and
# Ubuntu packages, and a runner builds it again, without Docker's cache, once it is a week old.
FROM ghcr.io/astral-sh/uv:latest AS uv

FROM ubuntu:24.04

ARG NODE_MAJOR=22
ARG PYTHON_VERSION=3.15

ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update \
    && apt-get upgrade --yes \
    && apt-get install --yes --no-install-recommends build-essential ca-certificates curl git git-lfs gnupg \
    && curl --fail --silent --show-error --location --retry 5 --retry-connrefused "https://deb.nodesource.com/setup_${NODE_MAJOR}.x" | bash - \
    && apt-get install --yes --no-install-recommends nodejs \
    && rm -rf /var/lib/apt/lists/*

# global, and their auto-updaters off (below), as `fact` cannot write there: a new CLI comes with a rebuilt image
RUN npm install --global @anthropic-ai/claude-code @openai/codex @earendil-works/pi-coding-agent && npm cache clean --force

COPY --from=uv /uv /uvx /usr/local/bin/

# the base image's own `ubuntu` user holds uid 1000
RUN userdel --remove ubuntu \
    && useradd --create-home --uid 1000 --shell /bin/bash fact \
    && mkdir /workspace /repos \
    && chown fact:fact /workspace /repos

USER fact
ENV PATH=/home/fact/.local/bin:$PATH \
    UV_PYTHON_PREFERENCE=only-managed \
    DISABLE_AUTOUPDATER=1
RUN uv python install "${PYTHON_VERSION}"
WORKDIR /workspace
