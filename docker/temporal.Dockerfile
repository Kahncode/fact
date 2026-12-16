# The `temporal` service's image (`docs/guides/deploy.md`, `docs/spec/hosting.md`): Temporal's server built with fact's
# authorizer (deploy/temporal/server/, the one change config cannot make), its config (deploy/temporal/config.yaml: TLS
# on the public frontend, the JWT claim mapper and authorizer) and start.py, which brings the schema of `temporal-db` up
# to date, registers the namespace and runs the server. Its variables are in docs/guides/deploy.md.
# Build from the repository root: docker build -f docker/temporal.Dockerfile .

FROM golang:1.26.11-alpine AS server
ENV CGO_ENABLED=0
WORKDIR /src
COPY deploy/temporal/server/go.mod deploy/temporal/server/go.sum ./
RUN go mod download
COPY deploy/temporal/server/ ./
RUN go vet ./... && go test ./... && go build -trimpath -o /out/temporal-server .

# temporal-sql-tool (the schema) and the temporal CLI (the namespace), of the server's version
FROM temporalio/admin-tools:1.32.2 AS tools

FROM python:3.15-alpine
RUN apk add --no-cache ca-certificates tzdata \
    && addgroup -g 1000 temporal \
    && adduser -u 1000 -G temporal -D temporal \
    && install -d -o temporal -g temporal /etc/temporal
COPY --from=server /out/temporal-server /usr/local/bin/
COPY --from=tools /usr/local/bin/temporal /usr/local/bin/temporal-sql-tool /usr/local/bin/
COPY --chown=temporal:temporal deploy/temporal/config.yaml deploy/temporal/start.py /etc/temporal/
USER temporal
WORKDIR /etc/temporal
ENV PYTHONUNBUFFERED=1
CMD ["python", "/etc/temporal/start.py"]
