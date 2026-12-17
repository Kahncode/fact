# fact's sandbox: one container per run of fact's own tasks (docs/spec/sandboxes.md, `docker` pool).
# git and git-lfs for the clone, Python 3.15 and uv for `.fact/repo.yaml`'s setup, lint and test commands, pnpm
# (corepack) for the UI's packages in that setup, Node and the Claude Code CLI for agent sessions, Chromium's headless
# shell and its libraries for the UI's Playwright scenarios. The worker runs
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
    && curl --fail --silent --show-error --location --retry 5 --retry-connrefused "https://deb.nodesource.com/setup_${NODE_MAJOR}.x" | bash - \
    && apt-get install --yes --no-install-recommends nodejs \
    && rm -rf /var/lib/apt/lists/*

# Claude Code and Pi from npm, global; Claude Code's auto-updater is off (below), as `fact` cannot write there: a new
# CLI comes with a rebuilt image
RUN npm install --global @anthropic-ai/claude-code @earendil-works/pi-coding-agent && npm cache clean --force

# pnpm through corepack, which fetches the version web/package.json pins on first use, without asking
RUN corepack enable
ENV COREPACK_ENABLE_DOWNLOAD_PROMPT=0

COPY --from=uv /uv /uvx /usr/local/bin/

# Chromium's headless shell for the UI's Playwright scenarios (`pnpm e2e` in web/, headless): its system libraries need
# root and apt, so they come with the image, as `playwright install --with-deps chromium` does in CI. The browser goes
# into a shared folder that `fact` owns (below), so `pnpm exec playwright install --only-shell chromium` finds it at
# this version, and downloads a newer one there without root when web/'s Playwright moves ahead of PLAYWRIGHT_VERSION;
# keep it matched to web/pnpm-lock.yaml.
ARG PLAYWRIGHT_VERSION=1.65.1
ENV PLAYWRIGHT_BROWSERS_PATH=/opt/playwright
RUN npx --yes "playwright@${PLAYWRIGHT_VERSION}" install --with-deps --only-shell chromium \
    && npm cache clean --force \
    && rm -rf /var/lib/apt/lists/* /root/.npm

# The Temporal servers the tests start, so a run's tests never download one (a download fails on a network or clock
# hiccup in the container): the Java test server for `start_time_skipping` and the Temporal CLI's dev server for
# `start_local`, at /opt/temporal, where testing/temporal_server.py looks first. Their versions are testing/temporal_cli.py's
# and testing/temporal_test_server.py's `VERSION` (testing/test_temporal_server.py checks they match): change them together.
ARG TEMPORAL_TEST_SERVER_VERSION=1.42.0
ARG TEMPORAL_CLI_VERSION=1.10.2
# Each archive is downloaded to a file, retried on a network error or a 5xx, then extracted: a retry never appends to a
# half-read pipe.
RUN arch="$(dpkg --print-architecture)" \
    && mkdir /opt/temporal \
    && curl --fail --silent --show-error --location --retry 5 --retry-connrefused --output /tmp/test-server.tar.gz \
        "https://github.com/temporalio/sdk-java/releases/download/v${TEMPORAL_TEST_SERVER_VERSION}/temporal-test-server_${TEMPORAL_TEST_SERVER_VERSION}_linux_${arch}.tar.gz" \
    && tar --extract --gzip --file /tmp/test-server.tar.gz --directory /opt/temporal --strip-components=1 \
        "temporal-test-server_${TEMPORAL_TEST_SERVER_VERSION}_linux_${arch}/temporal-test-server" \
    && curl --fail --silent --show-error --location --retry 5 --retry-connrefused --output /tmp/temporal-cli.tar.gz \
        "https://github.com/temporalio/cli/releases/download/v${TEMPORAL_CLI_VERSION}/temporal_cli_${TEMPORAL_CLI_VERSION}_linux_${arch}.tar.gz" \
    && tar --extract --gzip --file /tmp/temporal-cli.tar.gz --directory /opt/temporal temporal \
    && rm /tmp/test-server.tar.gz /tmp/temporal-cli.tar.gz

# The pinned betterleaks (`fact.core.secrets`), so the tests' scans never download it (conftest.py), at /opt/fact/tools,
# where `fact.core.betterleaks.binary` looks first. This folder is the image's whole build context, so it cannot run
# core/src/fact/core/betterleaks.py as the Railway images do: the version and SHA-256s below are copies of that file's
# `VERSION` and `SHA256`, which core/tests/test_betterleaks.py checks match, and the archive is checked before it is
# extracted.
ARG BETTERLEAKS_VERSION=1.10.1
ARG BETTERLEAKS_SHA256_LINUX_X64=c174b42d7aa60caf58c0c3e555c0e4bed01fe6b0d99a412bce777b5af4ce913e
ARG BETTERLEAKS_SHA256_LINUX_ARM64=62a63199f9f61a6b5e5a6f58f048493db20fbc8c770014f4d903a4d97886e1bf
RUN case "$(dpkg --print-architecture)" in \
        amd64) platform=linux_x64; sha256="${BETTERLEAKS_SHA256_LINUX_X64}" ;; \
        arm64) platform=linux_arm64; sha256="${BETTERLEAKS_SHA256_LINUX_ARM64}" ;; \
        *) echo "betterleaks: no release for $(dpkg --print-architecture)" >&2; exit 1 ;; \
    esac \
    && target="/opt/fact/tools/betterleaks/${BETTERLEAKS_VERSION}/${platform}" \
    && mkdir -p "${target}" \
    && curl --fail --silent --show-error --location --retry 5 --retry-connrefused --output /tmp/betterleaks.tar.gz \
        "https://github.com/betterleaks/betterleaks/releases/download/v${BETTERLEAKS_VERSION}/betterleaks_${BETTERLEAKS_VERSION}_${platform}.tar.gz" \
    && echo "${sha256}  /tmp/betterleaks.tar.gz" | sha256sum --check --strict \
    && tar --extract --gzip --file /tmp/betterleaks.tar.gz --directory "${target}" betterleaks \
    && rm /tmp/betterleaks.tar.gz \
    && "${target}/betterleaks" version

# the base image's own `ubuntu` user holds uid 1000
RUN userdel --remove ubuntu \
    && useradd --create-home --uid 1000 --shell /bin/bash fact \
    && mkdir /workspace \
    && chown fact:fact /workspace \
    && chown -R fact:fact "${PLAYWRIGHT_BROWSERS_PATH}" /opt/temporal

USER fact
ENV PATH=/home/fact/.local/bin:$PATH \
    UV_PYTHON_PREFERENCE=only-managed \
    DISABLE_AUTOUPDATER=1
RUN uv python install "${PYTHON_VERSION}"
WORKDIR /workspace
