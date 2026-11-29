# fact's sandbox: one container per run of fact's own tasks (docs/spec/09-runners-and-harnesses.md, `docker` pool).
# git and git-lfs for the clone, Python 3.15 and uv for `.fact/repo.yaml`'s setup, lint and test commands, pnpm
# (corepack) for the UI's packages in that setup, Node and the Claude Code CLI for agent sessions. The worker runs
# everything as `fact` (uid 1000) in /workspace, a Docker volume.
# The root filesystem stays writable, but the user is not root: an agent installs tools into its home (uv, npm), not
# with apt.
ARG UV_VERSION=0.13.9
FROM ghcr.io/astral-sh/uv:${UV_VERSION} AS uv

FROM ubuntu:24.04

ARG NODE_MAJOR=22
ARG PYTHON_VERSION=3.15

ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update \
    && apt-get install --yes --no-install-recommends ca-certificates curl git git-lfs gnupg \
    && curl --fail --silent --show-error --location "https://deb.nodesource.com/setup_${NODE_MAJOR}.x" | bash - \
    && apt-get install --yes --no-install-recommends nodejs \
    && rm -rf /var/lib/apt/lists/*

# Claude Code from npm, global; its auto-updater is off (below), as `fact` cannot write there: a new CLI comes with a
# rebuilt image
RUN npm install --global @anthropic-ai/claude-code && npm cache clean --force

# pnpm through corepack, which fetches the version web/package.json pins on first use, without asking
RUN corepack enable
ENV COREPACK_ENABLE_DOWNLOAD_PROMPT=0

COPY --from=uv /uv /uvx /usr/local/bin/

# the base image's own `ubuntu` user holds uid 1000
RUN userdel --remove ubuntu \
    && useradd --create-home --uid 1000 --shell /bin/bash fact \
    && mkdir /workspace \
    && chown fact:fact /workspace

USER fact
ENV PATH=/home/fact/.local/bin:$PATH \
    UV_PYTHON_PREFERENCE=only-managed \
    DISABLE_AUTOUPDATER=1
RUN uv python install "${PYTHON_VERSION}"
WORKDIR /workspace
