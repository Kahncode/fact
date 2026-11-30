# The `control-worker` image (`docs/deploy.md`): `python -m fact.worker --role control`, the workflows and the control
# activities only; every workspace activity runs on a runner (`fact runner` on the PC).
# Build from the repository root: docker build -f docker/control-worker.Dockerfile .

FROM debian:trixie-slim
# git: the worker clones each project's home to load its `.fact/` workflows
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
# The commit the image is built from: the image has no `.git`, and the factory SHA is half of every build id, which the
# runners on the PC (a checkout of the same commit) must match. Railway: FACT_FACTORY_SHA=${{RAILWAY_GIT_COMMIT_SHA}}.
ARG FACT_FACTORY_SHA=""
ENV FACT_FACTORY_SHA=$FACT_FACTORY_SHA
WORKDIR /app
COPY pyproject.toml uv.lock .python-version ./
COPY core/pyproject.toml core/
COPY api/pyproject.toml api/
COPY worker/pyproject.toml worker/
COPY sdk/pyproject.toml sdk/
COPY cli/pyproject.toml cli/
RUN uv sync --locked --no-dev --package fact-worker --no-install-workspace
COPY . .
RUN uv sync --locked --no-dev --package fact-worker
RUN mkdir -p /data
CMD ["python", "-m", "fact.worker", "--role", "control"]
