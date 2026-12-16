"""
Prepare, start and watch fact's Temporal server: the `temporal` image's entrypoint.

The image is `docker/temporal.Dockerfile`, its variables are in `docs/guides/deploy.md`.

1. With `TEMPORAL_JWKS` set (a JWKS document), write it to `JWKS_FILE`, which `config.yaml` reads by default (until
   fact's API publishes its JWKS and `TEMPORAL_JWKS_URL` points there).
2. On Postgres, create the `temporal` and `temporal_visibility` databases if missing and bring their schemas to the
   version this server ships (`temporal-sql-tool`, as Temporal's former auto-setup image did at every start).
3. Start the server, wait for its internal frontend and register the namespace (`DEFAULT_NAMESPACE`, retention
   `DEFAULT_NAMESPACE_RETENTION`) if missing, then run until the server exits, passing on SIGTERM and SIGINT.

Standard library only: the image has no packages. Every path and address can be overridden from the environment, so
the same script runs the server on a PC (`DB=sqlite`).
"""

import os
import signal
import subprocess
import sys
import time
from pathlib import Path

ENV = os.environ
CONFIG_FILE = ENV.get("FACT_TEMPORAL_CONFIG", "/etc/temporal/config.yaml")
JWKS_FILE = Path(ENV.get("FACT_TEMPORAL_JWKS_FILE", "/etc/temporal/jwks.json"))
INTERNAL_FRONTEND = ENV.get("FACT_TEMPORAL_INTERNAL_ADDRESS", "127.0.0.1:7236")
SERVER = ENV.get("FACT_TEMPORAL_SERVER_BIN", "temporal-server")
SQL_TOOL = ENV.get("FACT_TEMPORAL_SQL_TOOL_BIN", "temporal-sql-tool")
CLI = ENV.get("FACT_TEMPORAL_CLI_BIN", "temporal")
SCHEMAS = {
    ENV.get("DBNAME", "temporal"): "postgresql/v12/temporal",
    ENV.get("VISIBILITY_DBNAME", "temporal_visibility"): "postgresql/v12/visibility",
}
READY_TIMEOUT = 180


def log(message: str) -> None:
    print(f"start.py: {message}", flush=True)


def run(*argv: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    return subprocess.run(argv, check=check, capture_output=True, text=True)  # noqa: S603


def write_jwks() -> None:
    if jwks := ENV.get("TEMPORAL_JWKS"):
        JWKS_FILE.write_text(jwks, encoding="utf-8")
        log(f"wrote TEMPORAL_JWKS to {JWKS_FILE}")


def setup_schema() -> None:
    plugin = ENV.get("DB", "postgres12")
    if not plugin.startswith("postgres12"):
        return
    sql = [SQL_TOOL, "--plugin", plugin, "--endpoint", ENV["POSTGRES_SEEDS"], "--port", ENV.get("DB_PORT", "5432")]
    sql += ["--user", ENV["POSTGRES_USER"], "--password", ENV["POSTGRES_PWD"]]
    for database, schema in SCHEMAS.items():
        # The steps of Temporal's former auto-setup image, each a no-op when already done (a restart runs them again).
        run(*sql, "--database", database, "create-database")
        run(*sql, "--database", database, "setup-schema", "--version", "0.0")
        run(*sql, "--database", database, "update-schema", "--schema-name", schema)
        log(f"schema of {database} is current")


def ensure_namespace(server: subprocess.Popen) -> None:
    namespace = ENV.get("DEFAULT_NAMESPACE", "default")
    address = ["--address", INTERNAL_FRONTEND]
    deadline = time.monotonic() + READY_TIMEOUT
    while run(CLI, "operator", "cluster", "health", *address, check=False).returncode != 0:
        if server.poll() is not None:
            msg = f"the server exited ({server.returncode})"
            raise ChildProcessError(msg)
        if time.monotonic() > deadline:
            msg = f"the internal frontend {INTERNAL_FRONTEND} did not answer within {READY_TIMEOUT} s"
            raise TimeoutError(msg)
        time.sleep(2)
    if run(CLI, "operator", "namespace", "describe", "--namespace", namespace, *address, check=False).returncode == 0:
        return
    retention = ENV.get("DEFAULT_NAMESPACE_RETENTION", "14d")
    run(CLI, "operator", "namespace", "create", "--namespace", namespace, "--retention", retention, *address)
    log(f"registered namespace {namespace} (retention {retention})")


def main() -> int:
    write_jwks()
    try:
        setup_schema()
    except subprocess.CalledProcessError as exc:
        log(f"schema setup failed: {exc}\n{exc.stdout}{exc.stderr}")
        return 1
    server = subprocess.Popen([SERVER, "--config-file", CONFIG_FILE])  # noqa: S603
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda *_: server.terminate())
    try:
        ensure_namespace(server)
    except (subprocess.CalledProcessError, TimeoutError, ChildProcessError) as exc:
        log(f"could not register the namespace: {exc} {getattr(exc, 'stderr', '')}")
        server.terminate()
    return server.wait()


if __name__ == "__main__":
    sys.exit(main())
