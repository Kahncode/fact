# Connect a runner

How to connect a machine to the hosted factory: your PC, or a server. A runner runs its projects' workflows and every command, check and agent session of their runs. While none of a project's runners is connected, its tasks wait. How it works is in [Runners](../as-built/runners.md).

A runner opens outbound connections only: the API over HTTPS, and Temporal over TLS. One runner serves any number of pools.

## Once for the factory

1. Open Temporal's public frontend. Set `TEMPORAL_PUBLIC = True` in `.railway/railway.py` [in a PR](deploy-railway.md#changing-the-project): the next deploy after its merge gives `temporal` a TCP proxy to port `7233`.
2. Point the `temporal` CNAME at the proxy's host ([DNS](deploy-accounts.md#dns)), and note its port: the service's **Settings > Networking** shows it.
3. Give the address to the runners. In `fact.production.yaml`, set `temporal.public`:

   | Field | Value |
   | --- | --- |
   | `address` | `temporal.sofact.dev:<the TCP proxy's port>` |
   | `server_name` | `temporal.sofact.dev` |
   | `ca_cert` | The whole PEM of fact's CA certificate, `ca.pem` |

4. Deploy. `GET /api/v1/version` then answers them as `temporal`, and every installed runner connects with them.

The frontend serves TLS and refuses a call without a valid JWT; [`deploy/temporal/README.md`](../../deploy/temporal/README.md) says how to check it.

All three values are public. `ca.key` never goes there, nor on any server.

Change them there when the proxy's port or the CA changes.

## On each machine

1. Install uv and git, and Docker for `docker` pools; a `local` pool needs git LFS instead, and the agents its project uses, such as Claude Code. On a Linux server, prepare an account for the runner first, below. Run the rest as that user, never as root.
2. Install fact at the SHA the API runs, `factory_sha` in `https://api.sofact.dev/api/v1/version`:

   ```
   uv tool install "fact-cli @ git+https://github.com/Kahncode/fact@<SHA>#subdirectory=cli"
   ```

3. Join each pool with its token, from [The first pool tokens](deploy.md#the-first-pool-tokens) or the command the UI's **Connect a runner** shows:

   ```
   fact runner join --api https://api.sofact.dev --pool fact/docker --token <its token>
   ```

   It asks how the machine runs the pool, how many runs it takes at once, and which harnesses it runs, then connects. For each harness you tick, it asks for a subscription or an API key: a subscription is best on your own machine (a flat price, and fact leaves you a share), an API key on a server or an unattended machine (billed per call, no usage windows). Claude Code's token is made with `claude setup-token`, which it starts for you. Codex with a ChatGPT plan signs in with `codex login --device-auth`, which it starts too: first allow device code login in ChatGPT's Settings, Security.

4. Check it any time with `fact runner status`: the service, each pool (connected or not), how Docker runs, and how each harness signs in, such as "Codex: missing".

**On a Linux server**, the UI's **Connect a runner** gives these commands for Debian and Ubuntu. From your own account, with sudo; they can run again without harm:

```
id <user> >/dev/null 2>&1 || sudo useradd --create-home --shell /bin/bash <user>
sudo usermod -aG docker <user>
sudo loginctl enable-linger <user>
```

Then `sudo -iu <user>` for the rest: the account has no password, so `su - <user>` cannot open it. Lingering keeps the user's services running from boot with nobody signed in; without it, `join` fails for want of a systemd user session. The user needs no sudo.

**On Linux, a `docker` pool needs rootless Docker** or Docker Desktop, a server and your own computer alike. The `docker` group is as powerful as root, so `join` and `configure` refuse a `docker` pool on the system's Docker, and print the commands that set rootless Docker up for the account and take it out of the group. Run them, then `join` again. When Docker cannot apply a task's CPU, memory or process limit, `join`, `configure` and `status` print the `sudo` commands that fix it.

`join` checks the token and that the machine reaches Temporal, writes the runner home, then installs and starts the runner's user service. The service starts again at each sign-in and whenever it exits; its output is in `<runner home>/run/runner-service.log`.

| System | Runner home |
| --- | --- |
| Linux | `~/.local/share/fact` |
| macOS | `~/Library/Application Support/fact` |
| Windows | `%LOCALAPPDATA%\fact` |

A running runner serves a pool joined later within seconds, without a restart: `join` waits for it to connect, then shows its status.

**Slots belong to the machine.** Every pool it serves shares them, the next free one going to the pool with the fewest runs there. A pool has no other limit, unless its project caps it with `max_concurrent_runs`.

**To change anything later**, run `fact runner configure`. It asks what to configure:

- **All pools**, the default: how many runs this machine takes at once, which harnesses it runs, and the sign-ins every pool shares.
- One pool, by name: how this machine runs it, and its own sign-ins, such as another Claude account for that project. Removing a pool's own sign-in puts it back on the shared one.

`fact runner configure <project>/<pool>` goes straight to that pool, and `fact runner configure --slots 6` changes the slots alone. The runner applies a change at once, with no restart.

What `join` is told is not asked: `--type local` runs the pool on the machine itself instead of in containers, `--slots <n>` sets how many runs go at once, and `--env-file <path>` gives a file of secrets to that pool alone. `--yes` asks nothing. Secrets go in the runner home's `.env`, or in the pool's own file, which wins over it. `--no-service` runs the runner in the foreground instead.

To try it, press **Run now** on a task of the project: its run page shows the steps the runner runs.

## Afterwards

**Never upgrade a runner by hand.** Within a minute of the API running a new version, the runner starts it next to the one it runs, and stops the old one once its runs have drained.

**The `fact` command is updated by hand.** `fact runner update` brings it to the factory's version. `fact runner status` says when it is needed, and so do `join` and `configure`. It runs while runs are going on and interrupts none: only the launcher is replaced, and the runner's workers keep running. A `fact` installed before this command existed needs the install line above once more, with `--force`. An older `fact`, whose update stopped the runner, still does on its own update, and refuses while runs are going on unless `--force`; from the next update on, the runs carry on.

**A missing or refused credential pauses the pool.** The runner serves the project whatever secrets it holds. A step that needs one it lacks, or whose credential the provider refuses, pauses the pool, and one item in the Inbox names the machine and what it lacks. Run `fact runner configure` on that machine, then **Resume** the pool: the runs that waited go on.

**Pool tokens are its only credentials.** It refuses to start while its `.env` or environment holds `FACT_SERVICE_TOKEN`, `FACT_GITHUB_APP_PRIVATE_KEY` or `FACT_GITHUB_APP_PRIVATE_KEY_PATH`.

**An invalid token stops the whole runner.** The API refuses every call that carries a revoked token, or one of a deleted project (401), whatever other pools the runner serves. Leave that pool, below, and the others go on; to serve it again, make another token and join.

**To leave**, use `fact runner leave <project>/<pool>` for one pool, or `fact runner uninstall` for the whole runner, then `uv tool uninstall fact-cli`. Both refuse while a pool has runs going on, unless `--force`, which fails them.

**Error reports.** The runner reports fact's own bugs to the factory's Sentry, never anything of a project's code, commands or agents. Turn it off with `sentry.report_errors: false` in the runner home's `fact.yaml` (or `FACT_SENTRY__REPORT_ERRORS=false` in its `.env`); `fact runner status` says whether it is on.

## From a clone of fact

`uv run fact runner` in a clone (the VS Code launch configuration **fact runner (cloud)**) also works, each version from a pin of the clone. It takes nothing of Temporal from the API, so its `.env` names everything:

| Variable | Value |
| --- | --- |
| `FACT_API__URL` | `https://api.sofact.dev` |
| `FACT_TEMPORAL__ADDRESS` | `temporal.sofact.dev:<port>` |
| `FACT_TEMPORAL__TLS`, `FACT_TEMPORAL__JWT` | `true` |
| `FACT_TEMPORAL__CA_CERT` | The path of `ca.pem` |
| `FACT_TEMPORAL__SERVER_NAME` | `temporal.sofact.dev` |
| `FACT_RUNNER__POOLS` | `[{"pool": "fact/docker", "token_env": "FACT_POOL_TOKEN_1"}]` |
| `FACT_POOL_TOKEN_<n>` | Each pool's token |
| `FACT_DATA_DIR` | A data folder of its own |

Add the harnesses' secrets there too.
