# fact's stock light image: the sandbox of every light workspace on a `docker` pool (`FactWorkflow.light_workspace`:
# planning, onboarding), whatever the project's own sandboxes are (fact.core.sandboxes): one container per run, but one
# shared per pool for the chats, each a folder of its own (fact.core.light_sandbox).
# git and git-lfs for the clones of the runner's repository cache (mounted read-only at /repos; fact fills it in a
# container of its own from this image, which gives the volume /repos' owner the first time), Node and the CLIs of the
# harnesses fact ships (Claude Code, Codex, Pi) for the agent sessions, Python 3.15 and uv for onboarding's scripts
# (`uvx ... fact-scaffold`, `fact-check`), which install fact's SDK at run time. Nothing of the repositories runs here but an onboarded `.fact/`, imported by the
# check. The worker runs everything as `fact` (uid 1000) in /workspace, a Docker volume.
ARG UV_VERSION=0.13.9
FROM ghcr.io/astral-sh/uv:${UV_VERSION} AS uv

FROM ubuntu:24.04

ARG NODE_MAJOR=22
ARG PYTHON_VERSION=3.15

ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update \
    && apt-get install --yes --no-install-recommends ca-certificates curl git git-lfs gnupg \
    && curl --fail --silent --show-error --location --retry 5 --retry-connrefused "https://deb.nodesource.com/setup_${NODE_MAJOR}.x" | bash - \
    && apt-get install --yes --no-install-recommends nodejs \
    && rm -rf /var/lib/apt/lists/*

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
