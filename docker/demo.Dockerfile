# The `demo` image (`docs/guides/deploy-demo.md`, Deploy the demo; `docs/spec/demo.md`, The demo): fact's API and built
# UI serving a demo bundle, a static snapshot of one project, read only (`python -m fact.api.demo`). It needs no secret
# and no variable: the bundle `scripts/demo_snapshot.py` wrote is read from the volume mounted at /bundle, and the
# server works on a fresh copy of it, so the volume is never written. Not in .railway/railway.py: it is deployed by
# hand, to the Railway environment `demo`.
# Build from the repository root: docker build -f docker/demo.Dockerfile .

# The UI's brand images are in git LFS, which Railway's checkout lacks: as in docker/api.Dockerfile, this stage swaps
# each pointer under web/public/ for its object.
FROM python:3.15-alpine AS lfs
ARG FACT_LFS_REPOSITORY=Kahncode/fact
RUN apk add --no-cache ca-certificates
COPY deploy/api/lfs_fetch.py /lfs_fetch.py
COPY web/public /public
RUN python /lfs_fetch.py /public --repository "$FACT_LFS_REPOSITORY"

# The UI, built with no Supabase (the demo has no sign-in) and no Sentry upload
FROM node:22-slim AS ui
ENV COREPACK_ENABLE_DOWNLOAD_PROMPT=0
RUN corepack enable
WORKDIR /app/web
COPY web/package.json web/pnpm-lock.yaml web/pnpm-workspace.yaml ./
RUN pnpm install --frozen-lockfile
COPY web/ ./
COPY --from=lfs /public ./public
# The rootless Docker steps, which the UI shows as `fact runner join` prints them (web/src/lib/runner-setup.ts)
COPY core/src/fact/core/rootless_docker /app/core/src/fact/core/rootless_docker
COPY pyproject.toml /app/pyproject.toml
ARG FACT_FACTORY_SHA=""
ARG RAILWAY_GIT_COMMIT_SHA=""
ENV FACT_FACTORY_SHA=${FACT_FACTORY_SHA:-$RAILWAY_GIT_COMMIT_SHA}
RUN pnpm build

FROM debian:trixie-slim
RUN apt-get update \
    && apt-get install --yes --no-install-recommends ca-certificates git \
    && rm -rf /var/lib/apt/lists/*
COPY --from=ghcr.io/astral-sh/uv:0.13.9 /uv /uvx /bin/
ENV UV_PYTHON_INSTALL_DIR=/opt/python \
    UV_PYTHON_PREFERENCE=only-managed \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    PATH=/app/.venv/bin:$PATH \
    PYTHONUNBUFFERED=1
WORKDIR /app
COPY pyproject.toml uv.lock .python-version ./
COPY core/pyproject.toml core/
COPY api/pyproject.toml api/
COPY worker/pyproject.toml worker/
COPY sdk/pyproject.toml sdk/
COPY cli/pyproject.toml cli/
COPY harness/pyproject.toml harness/
RUN uv sync --locked --no-dev --package fact-api --no-install-workspace
# The pinned betterleaks, which the API's writes scrub with (its start records the project and the version): installed
# here, never fetched at run time
COPY core/src/fact/core/betterleaks.py core/src/fact/core/release_download.py /tmp/fact-tools/
RUN python -I /tmp/fact-tools/betterleaks.py /opt/fact/tools && rm -r /tmp/fact-tools
COPY . .
RUN uv sync --locked --no-dev --package fact-api
# The commit the image is built from, below every step that does not need it, so a new commit reuses the layers above
ARG FACT_FACTORY_SHA=""
ARG RAILWAY_GIT_COMMIT_SHA=""
ENV FACT_FACTORY_SHA=${FACT_FACTORY_SHA:-$RAILWAY_GIT_COMMIT_SHA}
COPY --from=ui /app/web/dist web/dist
EXPOSE 8000
CMD ["python", "-m", "fact.api.demo", "--bundle", "/bundle", "--host", "::", "--port", "8000"]
