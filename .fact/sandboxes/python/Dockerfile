# fact's sandbox: one container per run of fact's own tasks (docs/spec/sandboxes.md, `docker` pool), built on fact's
# stock image (core/src/fact/core/stock_sandbox/: git, git-lfs, build-essential, Python 3.15, uv, Node, the harnesses'
# CLIs, the user `fact` and /workspace), which the runner passes as FACT_STOCK_IMAGE. This adds only what fact's
# repository needs besides: pnpm (corepack) for the UI's packages in `.fact/repo.yaml`'s setup, Chromium's headless
# shell and its libraries for the UI's Playwright scenarios, the Temporal servers and betterleaks its tests run.
# The root filesystem stays writable, but the user is not root: an agent installs tools into its home (uv, npm), not
# with apt.
ARG FACT_STOCK_IMAGE
FROM ${FACT_STOCK_IMAGE}

USER root

# pnpm through corepack, which fetches the version web/package.json pins on first use, without asking
RUN corepack enable
ENV COREPACK_ENABLE_DOWNLOAD_PROMPT=0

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
# `start_local`, at /opt/temporal, where testing/temporal_server.py looks first. Their versions are core/src/fact/core/temporal_cli.py's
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
ARG BETTERLEAKS_VERSION=2.0.3
ARG BETTERLEAKS_SHA256_LINUX_X64=08300905d9c526a19712779ba05084a734ed9fdcc633da72a8ec4a708a6ba2ac
ARG BETTERLEAKS_SHA256_LINUX_ARM64=8790663ed57553f56aa8b750773c745fc900a5bf88055a224317fea37f096927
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

RUN chown -R fact:fact "${PLAYWRIGHT_BROWSERS_PATH}" /opt/temporal

USER fact
WORKDIR /workspace
