# The `deploy-cron` service's image (`docs/guides/deploy-railway.md`, The hourly deploy): `scripts/deploy_cron.py`, which
# Railway runs every hour and which starts the `Deploy` workflow when `main` has a commit to deploy. The scripts it runs
# use the standard library alone. Build from the repository root: docker build -f docker/deploy-cron.Dockerfile .
FROM python:3.15-alpine
RUN apk add --no-cache ca-certificates git
WORKDIR /app
COPY scripts/*.py scripts/
ENV PYTHONUNBUFFERED=1
CMD ["python", "scripts/deploy_cron.py"]
