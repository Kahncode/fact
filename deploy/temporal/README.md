# Temporal on Railway

The `temporal` service (`docs/guides/deploy.md`; design and findings in `docs/spec/hosting.md`, Temporal on Railway):
Temporal
server 1.32.2 built with fact's authorizer, TLS on the public frontend, JWTs checked against a JWKS.

| File | What |
| --- | --- |
| `config.yaml` | The server config, a template filled from the service's variables (below) |
| `start.py` | The image's entrypoint: writes the JWKS file, brings the schemas up to date, starts the server, registers the `default` namespace (each project's, `fact-<project>`, is registered by the API) |
| `server/` | The server's Go `main`: Temporal's own, with fact's authorizer (`authorizer.go`, tests in `authorizer_test.go`) |
| `../../docker/temporal.Dockerfile` | The image: builds `server/` (running its tests), adds `temporal-sql-tool` and the `temporal` CLI |

Namespaces: each project has its own, `fact-<project>`, which holds its runs, its scheduled tasks' Schedules and the
`fire_schedule` workflows they start. The API registers it, with the retention of `temporal.retention_days`, when the
project is registered or activated and at each API start (so an emptied Temporal gets every active project's back), and
deletes it with the project. `default` (`DEFAULT_NAMESPACE`) holds nothing: it is the one a client connects with before
it asks for a project's. A runner's JWT names only its pools' projects' namespaces; the authorizer looks a `worker` role
up in the
call's own namespace, so it reaches no other (`authorizer_test.go`).

Ports: **7233** is the public frontend (TLS, JWT required), behind the TCP proxy at `temporal.sofact.dev`; **7236** is
the internal frontend (no TLS, no authorizer) for the services on Railway's private network
(`temporal.railway.internal:7236`). Never put a proxy or a domain on 7236.

## Variables

All declared in `.railway/railway.py`; only the certificate's two are set in Railway (`docs/guides/deploy-railway.md`).

| Variable | Value |
| --- | --- |
| `DB` | `postgres12` |
| `POSTGRES_SEEDS` | `${{temporal-db.PGHOST}}` (its private host) |
| `DB_PORT` | `${{temporal-db.PGPORT}}` |
| `POSTGRES_USER` | `${{temporal-db.PGUSER}}` |
| `POSTGRES_PWD` | `${{temporal-db.PGPASSWORD}}` |
| `DEFAULT_NAMESPACE` | `default` |
| `DEFAULT_NAMESPACE_RETENTION` | `14d` |
| `BIND_ON_IP` | `::` (Railway's private network is IPv6) |
| `TEMPORAL_BROADCAST_ADDRESS` | `::1` (one node) |
| `TEMPORAL_TLS_FRONTEND_CERT_DATA` | the base64 of `temporal.pem` (below) |
| `TEMPORAL_TLS_FRONTEND_KEY_DATA` | the base64 of `temporal.key` (below) |
| `TEMPORAL_JWKS_URL` | the API's JWKS, `http://api.railway.internal:8000/api/v1/temporal/jwks` over the private network (`FACT_TEMPORAL_JWT_KEY` on `api`) |
| `TEMPORAL_RUNNER_WORKFLOWS` | unset (off); `true` in the hosted factory (`.railway/railway.py`). `true` lets a `worker` JWT of a project's namespace (`fact-*`) also poll and complete that namespace's workflow tasks and its `control` queue, make a version of its worker deployment current, read its drainage and describe a workflow (to free a closed run's slot): a project's runners run its workflows and control activities (`docs/spec/project-isolation.md`, Project isolation) |

## The certificate

The frontend's certificate comes from fact's own CA, which clients pin (`docs/spec/hosting.md` says why). Make both
once, on
your PC, in a folder outside the repository (keys never go in git), with OpenSSL (Git for
Windows ships it). In Git Bash or MSYS2, run them with `MSYS_NO_PATHCONV=1` (Git Bash) or `MSYS2_ARG_CONV_EXCL='*'`
(MSYS2) set, or the shell rewrites `-subj "/CN=..."` into a Windows path and OpenSSL refuses the subject:

```
openssl req -x509 -newkey ec -pkeyopt ec_paramgen_curve:P-256 -nodes -days 3650 -subj "/CN=fact Temporal CA" -keyout ca.key -out ca.pem -addext "basicConstraints=critical,CA:TRUE" -addext "keyUsage=critical,keyCertSign,cRLSign"
openssl req -newkey ec -pkeyopt ec_paramgen_curve:P-256 -nodes -subj "/CN=temporal.sofact.dev" -keyout temporal.key -out temporal.csr
openssl x509 -req -in temporal.csr -CA ca.pem -CAkey ca.key -CAcreateserial -days 730 -out temporal.pem -extfile temporal.ext
```

where `temporal.ext` holds:

```
subjectAltName=DNS:temporal.sofact.dev
basicConstraints=critical,CA:FALSE
keyUsage=critical,digitalSignature
extendedKeyUsage=serverAuth
```

Keep `ca.key` in the password manager and off any server. `ca.pem` is public: runners trust it (the check's
`--ca-cert`). Set `TEMPORAL_TLS_FRONTEND_CERT_DATA` and `_KEY_DATA` to the base64 of `temporal.pem` and `temporal.key`
on one line (`python -c "import base64,sys;print(base64.b64encode(open(sys.argv[1],'rb').read()).decode())"
temporal.pem`).
The server logs a warning from 30 days before the certificate expires: make a new one with the last two commands and
redeploy.

## Checking it from the PC

1. `uv run python scripts/temporal_jwt_check.py jwks` creates a test key (`~/.fact-temporal-jwt-check.pem`) and prints
   its JWKS: for the check only, declare `TEMPORAL_JWKS` (that JWKS) instead of `TEMPORAL_JWKS_URL` on `temporal` in
   `.railway/railway.py`, set `TEMPORAL_PUBLIC = True` and apply from your checkout
   (`uv run --group deploy python scripts/railway_config.py apply`). Do the whole check between two deploys: a deploy
   of `main` applies `main`'s file, so it reverts this change or fails on it
   (`docs/guides/deploy-railway.md`, Changing the project).
2. `uv run python scripts/temporal_jwt_check.py check --address temporal.sofact.dev:<the TCP proxy's port> --ca-cert
   ca.pem`.
   It prints one `PASS` or `FAIL` line per check and exits 1 on any failure:

   ```
   PASS  no JWT: refused
   PASS  JWT signed by an unknown key: refused
   PASS  worker JWT: activity completed
   PASS  worker JWT: poll a queue that is no runner's: refused
   PASS  worker JWT of another namespace: poll a runner-* queue: refused
   PASS  worker JWT: start a workflow: refused
   PASS  worker JWT: signal a workflow: refused
   PASS  worker JWT: terminate a workflow: refused
   ```

The test key can sign any role, `admin` included: once done, put `TEMPORAL_JWKS_URL` back and apply again. Leave
`TEMPORAL_PUBLIC = True` while a runner connects from outside Railway (the PC's runner does,
`docs/guides/connect-a-runner.md`);
set it back to `False` only when none does.

## Trying it on a PC

`DB=sqlite` keeps everything in memory. With the 1.32.2 release's binaries (or `go build` in `server/`) and the
`temporal` CLI on PATH, a certificate for `localhost` (add `DNS:localhost` to `temporal.ext`), and the variables
`TEMPORAL_TLS_FRONTEND_CERT_DATA`, `_KEY_DATA` and `TEMPORAL_JWKS` set, run
`FACT_TEMPORAL_CONFIG=deploy/temporal/config.yaml FACT_TEMPORAL_JWKS_FILE=<a file> TEMPORAL_JWKS_URL=file://<that file>
python deploy/temporal/start.py`,
then the check with `--address 127.0.0.1:7233 --ca-cert ca.pem --server-name localhost`.
