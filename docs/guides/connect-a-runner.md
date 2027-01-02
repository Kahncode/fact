# Connect a runner

How to connect a machine to the hosted factory: your PC, or a server. A runner runs its projects' workflows and every
command, check and agent session of their runs. While none of a project's runners is connected, its tasks wait. How it
works is in [Runners](../as-built/runners.md).

A runner opens outbound connections only: the API over HTTPS, and Temporal over TLS. One runner serves any number of
pools.

## Once for the factory

1. Open Temporal's public frontend. Set `TEMPORAL_PUBLIC = True` in `.railway/railway.py` [in a
   PR](deploy-railway.md#changing-the-project): the next deploy after its merge gives `temporal` a TCP proxy to port
   `7233`.
2. Point the `temporal` CNAME at the proxy's host ([DNS](deploy-accounts.md#dns)), and note its port: the service's
   **Settings > Networking** shows it.
3. Give the address to the runners. In `fact.production.yaml`, set `temporal.public`:

   | Field | Value |
   | --- | --- |
   | `address` | `temporal.sofact.dev:<the TCP proxy's port>` |
   | `server_name` | `temporal.sofact.dev` |
   | `ca_cert` | The whole PEM of fact's CA certificate, `ca.pem` |

4. Deploy. `GET /api/v1/version` then answers them as `temporal`, and every installed runner connects with them.

The frontend serves TLS and refuses a call without a valid JWT;
[`deploy/temporal/README.md`](../../deploy/temporal/README.md) says how to check it.

All three values are public. `ca.key` never goes there, nor on any server.

Change them there when the proxy's port or the CA changes.

## On each machine

1. Install uv and git, and Docker for `docker` pools; a `local` pool needs git LFS instead, and the agents its project
   uses, such as Claude Code. On a Linux server, prepare an account for the runner first, below. Run the rest as that
   user, never as root.
2. Install fact at the SHA the API runs, `factory_sha` in `https://api.sofact.dev/api/v1/version`:

   ```
   uv tool install "fact-cli @ git+https://github.com/Kahncode/fact@<SHA>#subdirectory=cli"
   ```

3. Join each pool with its token, from [The first pool tokens](deploy.md#the-first-pool-tokens) or the command the UI's
   **Connect a runner** shows:

   ```
   fact runner join --api https://api.sofact.dev --pool fact/docker --token <its token>
   ```

   It asks how the machine runs the pool, how many runs it takes at once, and which harnesses it runs, then connects.
   For each harness you tick, it asks for a subscription or an API key: a subscription is best on your own machine (a
   flat price, and fact leaves you a share), an API key on a server or an unattended machine (billed per call, no usage
   windows). Claude Code's token is made with `claude setup-token`, which it starts for you. Codex with a ChatGPT plan
   signs in with `codex login --device-auth`, which it starts too: first allow device code login in ChatGPT's Settings,
   Security.

4. Check it any time with `fact runner status`: the service, each pool (connected or not, until when it is paused, and
   the state of each of its runs), how Docker runs, how each harness signs in, such as "Codex: missing", and the secrets
   the project's [scripts](script-steps.md#secrets) name and the machine lacks.

**On a Linux server**, the UI's **Connect a runner** gives these commands, for Debian 12 and Ubuntu 22.04, or later.
There are two blocks: the first, with `sudo`, installs Docker's rootless parts and makes an account for the runner; the
second, as that account, starts a Docker of its own, which cannot touch anything outside the account. The steps come
from Docker's own guide, [Rootless mode](https://docs.docker.com/engine/security/rootless/). `<account>` is the runner's
account, `fact` by default.

1. From your own account, one that can use `sudo`. It can run again without harm:

   ```
   # git, git LFS, and what Docker needs to run without root: user id mapping (uidmap) and a session bus for its service
   sudo apt-get update &&
   sudo apt-get install -y curl git git-lfs uidmap dbus-user-session &&

   # Docker, if missing, with its official installer, and its parts for running as an ordinary account
   { command -v docker >/dev/null || curl -fsSL https://get.docker.com | sudo sh; } &&
   sudo apt-get install -y docker-ce-rootless-extras &&

   # Ubuntu 24.04 and later only: lets Docker isolate containers without root, which the system blocks by default
   { [ "$(cat /proc/sys/kernel/apparmor_restrict_unprivileged_userns 2>/dev/null)" != 1 ] || {
     printf 'abi <abi/4.0>,\ninclude <tunables/global>\n"/usr/bin/rootlesskit" flags=(unconfined) {\n  userns,\n  include if exists <local/usr.bin.rootlesskit>\n}\n' |
     sudo tee /etc/apparmor.d/usr.bin.rootlesskit >/dev/null && sudo systemctl restart apparmor; }; } &&

   # The runner's account, if missing: no password, no admin rights
   { id <account> >/dev/null 2>&1 || sudo useradd --create-home --shell /bin/bash <account>; } &&

   # Checks that the account can map the user ids a container needs: useradd gives it a range of them
   { grep -q '^<account>:' /etc/subuid || { echo '<account> has no range of user ids in /etc/subuid' >&2; false; }; } &&

   # Keeps its services running from boot, with nobody signed in
   sudo loginctl enable-linger <account>
   ```

2. Open the account's shell with `sudo -iu <account>`: it has no password, so `su - <account>` cannot. Then start its
   Docker, install the runner and join the pool, with the command the UI shows or the lines above:

   ```
   # sudo opens no login session, so tell Docker where the account's runtime folder is
   export XDG_RUNTIME_DIR=/run/user/$(id -u) &&

   # Starts a Docker of the account's own, now and from boot, and makes it the one its docker commands reach
   dockerd-rootless-setuptool.sh install &&

   # Checks that Docker now runs without root
   docker info --format '{{.SecurityOptions}}' | grep -q rootless &&

   # Installs uv, if missing, then the runner, and joins this pool
   { [[ ":$PATH:" == *":$HOME/.local/bin:"* ]] || export PATH="$HOME/.local/bin:$PATH"; } &&
   { command -v uv >/dev/null || curl -LsSf https://astral.sh/uv/install.sh | sh; } &&
   uv tool install "fact-cli @ git+https://github.com/Kahncode/fact@<SHA>#subdirectory=cli" &&
   fact runner join --api https://api.sofact.dev --pool <project>/<pool> --token <its token>
   ```

A server whose pools are all `local` needs no Docker: its first block installs `curl git git-lfs` alone and leaves out
Docker, the AppArmor profile and the user ids, and its second starts at the uv lines.

Lingering keeps the account's services running from boot with nobody signed in; without it, `join` fails for want of a
systemd user session. The account needs no `sudo`.

Everything on the server still shares one kernel, memory, CPU and disk. Only a server or virtual machine of its own
isolates the runner from those.

**On Linux, a `docker` pool needs rootless Docker** or Docker Desktop, a server and your own computer alike. The
`docker` group is as powerful as root, so `join` and `configure` refuse a `docker` pool on the system's Docker, and
print the same steps. Run them, then `join` again. When Docker cannot apply a task's CPU, memory or process limit,
`join`, `configure` and `status` print the `sudo` commands that fix it.

**To move a runner already on the `docker` group** to rootless Docker, keep its account: its pools and tokens stay, so
nothing is joined again.

1. As the account, once every run `fact runner status` lists is paused, or it lists none: `fact runner stop`.
2. From your own account, run the first block above with the account's name, then take it out of the group:

   ```
   sudo gpasswd -d <account> docker
   ```

3. Restart the server: leaving a group applies to new sessions only.
4. As the account (`sudo -iu <account>`), run the second block down to `docker info`, without the lines that install the
   runner. `docker context ls` then shows `rootless` as the current one.
5. Still as the account: `fact runner start`. If the restart started the runner already, run `fact runner stop` first: a
   runner started before its Docker keeps failing on the system's.

The first run waits for the images, which the new Docker builds again. What the runner left in the system's Docker stays
there: [the research page](../research/rootless-docker.md#the-first-setup-liquid-moved-in-place) has the commands that
remove it.

`join` checks the token and that the machine reaches Temporal, writes the runner home, then installs and starts the
runner's user service. The service starts again at each sign-in and whenever it exits; its output is in `<runner
home>/run/runner-service.log`.

| System | Runner home |
| --- | --- |
| Linux | `~/.local/share/fact` |
| macOS | `~/Library/Application Support/fact` |
| Windows | `%LOCALAPPDATA%\fact` |

A running runner serves a pool joined later within seconds, without a restart: `join` waits for it to connect, then
shows its status.

**Slots belong to the machine.** Every pool it serves shares them, the next free one going to the pool with the fewest
runs there. A pool has no other limit, unless its project caps it with `max_concurrent_runs`.

**To change anything later**, run `fact runner configure`. It asks what to configure:

- **All pools**, the default: how many runs this machine takes at once, which harnesses it runs, the sign-ins every pool
  shares, and how much of each subscription is left to you.
- One pool, by name: how this machine runs it, and its own sign-ins, such as another Claude account for that project.
  Removing a pool's own sign-in puts it back on the shared one.

`fact runner configure <project>/<pool>` goes straight to that pool, and `fact runner configure --slots 6` changes the
slots alone. The runner applies a change at once, with no restart.

**The usage reserve is the share of your subscription fact leaves you.** With a reserve of 10%, the runner pauses its
pools once 90% of a usage window is used, until that window resets; tasks already running go on. Claude and Codex each
have their own: by default 10% of the five-hour window and 5% of the weekly one, and for Codex 5% of the 30-day one, the
only window of a free ChatGPT plan. To change them, run `fact runner configure`, choose **All pools**, and answer in
percent after the sign-ins. A runner already running applies the change within seconds, but a pause already set keeps
its end: **Resume** the pool to end it sooner. `fact runner status` shows the reserves. An API key has no usage window,
so no reserve.

They are kept in the runner home's `fact.yaml`, as shares from 0 to 1:

```yaml
claude:
  reserve:
    five_hour: 0.1
    weekly: 0.05
codex:
  reserve:
    five_hour: 0.1
    weekly: 0.05
    monthly: 0.05
```

What `join` is told is not asked: `--type local` runs the pool on the machine itself instead of in containers, `--slots
<n>` sets how many runs go at once, and `--env-file <path>` gives a file of secrets to that pool alone. `--yes` asks
nothing. Secrets go in the runner home's `.env`, or in the pool's own file, which wins over it. `--no-service` runs the
runner in the foreground instead.

To try it, press **Run now** on a task of the project: its run page shows the steps the runner runs.

## Afterwards

**Never upgrade a runner by hand.** Within a minute of the API running a new version, the runner starts it next to the
one it runs, and stops the old one once its runs have drained.

**The `fact` command is updated by hand.** `fact runner update` brings it to the factory's version. `fact runner status`
says when it is needed, and so do `join` and `configure`. It runs while runs are going on and interrupts none: only the
launcher is replaced, and the runner's workers keep running. A `fact` installed before this command existed needs the
install line above once more, with `--force`. An older `fact`, whose update stopped the runner, still does on its own
update, and refuses while runs are going on unless `--force`; from the next update on, the runs carry on.

**A missing or refused credential pauses the pool.** The runner serves the project whatever secrets it holds. A step
that needs one it lacks, or whose credential the provider refuses, pauses the pool, and the project's banner names the
machine and what it lacks. Run `fact runner configure` on that machine for a harness's, or add a script's secret to the
runner home's `.env` or the pool's own file, then **Resume** the pool: the runs that waited go on.

**Pool tokens are its only credentials.** It refuses to start while its `.env` or environment holds
`FACT_SERVICE_TOKEN`, `FACT_GITHUB_APP_PRIVATE_KEY` or `FACT_GITHUB_APP_PRIVATE_KEY_PATH`.

**A pool whose token is revoked leaves the runner by itself.** When someone removes the runner in the project's
Settings, or deletes the project, the runner takes that pool out of its home within a minute, says so in its log, and
goes on with its other pools. The pool's own secrets file stays. To serve the pool again, make another token and join. A
runner left with no pool stays up and waits for the next `join`.

**A token the factory does not know stops the whole runner**, as does one that another machine uses: the API refuses
every call that carries it, whatever other pools the runner serves. `fact runner status` then says that the API refuses
the runner's calls. Leave that pool, below, and the others go on.

**To leave**, use `fact runner leave <project>/<pool>` for one pool, or `fact runner uninstall` for the whole runner,
then `uv tool uninstall fact-cli`. Both refuse while a pool has runs going on, unless `--force`, which fails them.

**Error reports.** The runner reports fact's own bugs to the factory's Sentry, never anything of a project's code,
commands or agents. Turn it off with `sentry.report_errors: false` in the runner home's `fact.yaml` (or
`FACT_SENTRY__REPORT_ERRORS=false` in its `.env`); `fact runner status` says whether it is on.

## From a clone of fact

`uv run fact runner` in a clone (the VS Code launch configuration **fact runner (cloud)**) also works, each version from
a pin of the clone. It takes nothing of Temporal from the API, so its `.env` names everything:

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
