# The `api` image (`docs/guides/deploy.md`): the FastAPI app serving the built UI, migrations (`python -m
# fact.core.migrate`, the pre-deploy command in .railway/railway.py) and the foreman (`python -m fact.api.foreman`, the
# always-on `foreman` service). Build from the repository root: docker build -f docker/api.Dockerfile .

# The UI's brand images (web/public/brand/*.png, the pencil masks in web/public/brand/pencil/) are in git LFS, and Railway builds from a GitHub checkout without it,
# so they arrive as pointer files: this stage swaps each pointer under web/public/ for its object, from GitHub's LFS
# API (deploy/api/lfs_fetch.py; a checkout with LFS downloads nothing). Only this image needs it: no other image uses
# LFS files.
# The other way is to build the images in GitHub Actions from a checkout with LFS and have Railway deploy them (#117):
# not done for now, as building every image in CI on each push to main is slower than Railway's own parallel builds.
FROM python:3.15-alpine AS lfs
ARG FACT_LFS_REPOSITORY=Kahncode/fact
RUN apk add --no-cache ca-certificates
COPY deploy/api/lfs_fetch.py /lfs_fetch.py
COPY web/public /public
RUN python /lfs_fetch.py /public --repository "$FACT_LFS_REPOSITORY"

FROM node:22-slim AS ui
# Public values the UI is built with (Supabase sign-in); without them its login page asks for a `fact dev` link.
# Railway passes a service variable of the same name as the build argument.
ARG VITE_SUPABASE_URL
ARG VITE_SUPABASE_PUBLISHABLE_KEY
ENV COREPACK_ENABLE_DOWNLOAD_PROMPT=0
RUN corepack enable
WORKDIR /app/web
COPY web/package.json web/pnpm-lock.yaml web/pnpm-workspace.yaml ./
RUN pnpm install --frozen-lockfile
COPY web/ ./
COPY --from=lfs /public ./public
# The rootless Docker steps, which the UI shows as `fact runner join` prints them (web/src/lib/runner-setup.ts)
COPY core/src/fact/core/rootless_docker /app/core/src/fact/core/rootless_docker
# fact's version, which vite.config.ts reads for the release the source maps are uploaded for
COPY pyproject.toml /app/pyproject.toml
# The commit the UI is built from (vite.config.ts reads it, as the image has no `.git`): the same as the API's below
ARG FACT_FACTORY_SHA=""
ARG RAILWAY_GIT_COMMIT_SHA=""
ENV FACT_FACTORY_SHA=${FACT_FACTORY_SHA:-$RAILWAY_GIT_COMMIT_SHA}
# A Sentry organization auth token (`docs/guides/deploy-railway-variables.md`): with it the build uploads the UI's
# source maps for the release and deletes them from `dist`; without it (CI's `images` job, a local build) it uploads
# nothing. Only this stage sees it: the final image copies `dist` alone.
ARG SENTRY_AUTH_TOKEN=""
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
    PYTHONUNBUFFERED=1 \
    FACT_ENV=production
WORKDIR /app
# Dependencies first, from the lock alone, so a code change reuses this layer (and the commit's SHA comes after them)
COPY pyproject.toml uv.lock .python-version ./
COPY core/pyproject.toml core/
COPY api/pyproject.toml api/
COPY worker/pyproject.toml worker/
COPY sdk/pyproject.toml sdk/
COPY cli/pyproject.toml cli/
COPY harness/pyproject.toml harness/
RUN uv sync --locked --no-dev --package fact-api --no-install-workspace
# The pinned betterleaks (`fact.core.secrets`), downloaded and checked against its SHA-256 by the module that pins it,
# alone (standard library only, with the shared downloader beside it), at /opt/fact/tools, where
# `fact.core.betterleaks.binary` looks first
COPY core/src/fact/core/betterleaks.py core/src/fact/core/release_download.py /tmp/fact-tools/
RUN python -I /tmp/fact-tools/betterleaks.py /opt/fact/tools && rm -r /tmp/fact-tools
COPY . .
RUN uv sync --locked --no-dev --package fact-api
# The commit the image is built from (the image has no `.git`): `GET /api/v1/version` names it, and the runners
# follow it. Railway passes its own RAILWAY_GIT_COMMIT_SHA to the build; FACT_FACTORY_SHA (CI's
# `images` job) takes precedence. Set below every step that does not need it, so a new commit reuses the dependency
# and betterleaks layers above.
ARG FACT_FACTORY_SHA=""
ARG RAILWAY_GIT_COMMIT_SHA=""
ENV FACT_FACTORY_SHA=${FACT_FACTORY_SHA:-$RAILWAY_GIT_COMMIT_SHA}
COPY --from=ui /app/web/dist web/dist
RUN mkdir -p /data
EXPOSE 8000
CMD ["python", "-m", "fact.api"]
