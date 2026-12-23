# fact's stock image with pnpm (through corepack) and the system libraries Chromium needs, for Playwright. The browser
# itself comes with the project's own Playwright version, installed by `setup` in .fact/repo.yaml.
ARG FACT_STOCK_IMAGE
FROM ${FACT_STOCK_IMAGE}
USER root
RUN corepack enable \
    && npx --yes playwright install-deps chromium
USER fact
