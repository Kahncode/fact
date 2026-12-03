# The `control-worker` image (`docs/deploy.md`): `fact control`, a supervisor following the API's version
# (`docs/spec/19-cloud.md`, Upgrades): it fetches each version to serve from `upgrade.repository` into /data, syncs it
# with uv and runs its `python -m fact.worker --role control` (the workflows and the control activities only; every
# workspace activity runs on a runner, `fact runner` on the PC). A version bump needs no redeploy of this image.
# Build from the repository root: docker build -f docker/control-worker.Dockerfile .

FROM debian:trixie-slim
# git: the supervisor fetches the factory's versions, and the worker clones each project's home to load its `.fact/`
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
COPY pyproject.toml uv.lock .python-version ./
COPY core/pyproject.toml core/
COPY api/pyproject.toml api/
COPY worker/pyproject.toml worker/
COPY sdk/pyproject.toml sdk/
COPY cli/pyproject.toml cli/
COPY harness/pyproject.toml harness/
RUN uv sync --locked --no-dev --package fact-cli --no-install-workspace
COPY . .
RUN uv sync --locked --no-dev --package fact-cli
RUN mkdir -p /data
CMD ["fact", "control"]
