# Rootless Docker for a runner

What rootless Docker needs on a Linux server to run fact's sandboxes, and the commands that set it up. The design is in [connecting a runner](../spec/connecting-a-runner.md#docker-on-a-linux-server). The commands below are drafts until a first setup on a real server confirms each one (the checklist at the end).

## What it is

A Docker daemon (`dockerd`) that runs as an ordinary account, inside a user namespace that rootlesskit makes. Root in a container maps to that account, and other container ids map to the account's sub-ids (`/etc/subuid`, `/etc/subgid`). Its socket is `/run/user/<uid>/docker.sock`. Its images, containers and volumes are in `~/.local/share/docker`. It is a `systemd --user` service of the account (`docker.service`), so it runs from boot only with lingering on.

Docker's setup tool, `dockerd-rootless-setuptool.sh install`, run as the account, writes that unit, starts it, and makes a CLI context `rootless` the account's current one. A `docker` command of the account then reaches the rootless daemon with no `DOCKER_HOST`.

## What it needs from the system

| Need | Package or setting | Notes |
| --- | --- | --- |
| `newuidmap`, `newgidmap` | `uidmap` | Missing on a minimal Debian |
| rootlesskit and the setup tool | `docker-ce-rootless-extras` | Installed with `docker-ce` by `get.docker.com` |
| Sub-ids for the account | `/etc/subuid`, `/etc/subgid` | `useradd` adds a range when those files exist (Debian, Ubuntu) |
| cgroup v2 | the kernel and systemd | Debian 11 and Ubuntu 21.10 on |
| The `cpu`, `memory` and `pids` controllers in the user's session | a drop-in for the account's own `user@<uid>.service`: `Delegate=cpu memory pids` | Without `cpu`, `docker run --cpus` is refused. systemd 257 (Debian 13) already delegates the three, so only `join`'s check prints it, where it is missing |
| User namespaces allowed to rootlesskit | an AppArmor profile for `/usr/bin/rootlesskit` | Only where `kernel.apparmor_restrict_unprivileged_userns` is `1`, Ubuntu 24.04 on |
| A user session from boot | `loginctl enable-linger <account>` | Already in Prepare the server |

A kernel from 5.11 lets rootless use `overlay2`. Older ones fall back to `fuse-overlayfs` or `vfs`, which is slow and costs disk.

What rootless cannot do: `--privileged` grants only the account's own rights, no mounts, no raw devices, no ports under 1024, and the network goes through a user-space stack (`slirp4netns` or `pasta`), slower than a bridge. fact's sandbox uses none of these.

## liquid, before

The hosted factory's runner machine, looked at on 2026-12-23:

- Debian 13 (trixie), kernel 6.12, cgroup v2, systemd 257;
- Docker 29.10 from Docker's packages, with `dockerd-rootless-setuptool.sh` and `rootlesskit` installed, `newuidmap` missing;
- the `factor` session has `cpu memory pids` delegated;
- no `apparmor_restrict_unprivileged_userns`;
- `factor` is in the `docker` group;
- 12 CPUs, 31 GB of memory, 446 GB free.

## The commands, drafted

`<account>` is the runner's account, `fact` by default.

**Prepare the server**, from the person's own account, with sudo. One `&&` list, safe to run again:

```
# git, git LFS, Docker and its rootless parts, if missing
sudo apt-get update &&
sudo apt-get install -y curl git git-lfs uidmap dbus-user-session &&
{ command -v docker >/dev/null || curl -fsSL https://get.docker.com | sudo sh; } &&
sudo apt-get install -y docker-ce-rootless-extras &&

# Ubuntu 24.04 on: let rootless Docker make user namespaces
{ [ "$(cat /proc/sys/kernel/apparmor_restrict_unprivileged_userns 2>/dev/null)" != 1 ] ||
  printf 'abi <abi/4.0>,\ninclude <tunables/global>\n"/usr/bin/rootlesskit" flags=(unconfined) {\n  userns,\n  include if exists <local/usr.bin.rootlesskit>\n}\n' |
  sudo tee /etc/apparmor.d/usr.bin.rootlesskit >/dev/null && sudo systemctl restart apparmor; } &&

# The runner's account, if missing: no password, no admin rights, no docker group
{ id <account> >/dev/null 2>&1 || sudo useradd --create-home --shell /bin/bash <account>; } &&
grep -q '^<account>:' /etc/subuid &&

# Keep its services running from boot, with nobody signed in
sudo loginctl enable-linger <account>
```

Then `sudo -iu <account>`.

**The account's own block**, before fact's install line:

```
export XDG_RUNTIME_DIR=/run/user/$(id -u) &&
dockerd-rootless-setuptool.sh install &&
docker info --format '{{.SecurityOptions}}' | grep -q rootless
```

`sudo -iu` and `su` start no login session, so `XDG_RUNTIME_DIR` is not set: the setup tool refuses to go on without it, and `systemctl --user` would not find the account's systemd. The export gives it. A sign-in to the account over SSH, or `machinectl shell <account>@` (package `systemd-container`), opens a real session that sets it. Then the install and `join` lines, as today.

## The first setup: liquid, moved in place

The first setup on a real server is liquid's own move, made by the person by hand with the drafts above, on today's fact: the runner only runs `docker`, so it needs no change to use a rootless daemon. `factor` stays the runner's account, and its runner home keeps its pools and tokens, so nothing is joined again:

1. As `factor`, once `fact runner status` shows no runs: `fact runner stop`.
2. As the person: `uidmap` and `dbus-user-session` (the rest is there), the sub-id check, then `sudo gpasswd -d factor docker`. The controllers are delegated already on Debian 13.
3. Reboot: leaving the group applies to new sessions only, and the reboot tests the start from boot.
4. As `factor` (`sudo -iu factor`): the account's block, `docker context ls` showing `rootless` current, then `fact runner start`.
5. Run a task. The first run waits for the images: the new daemon has none.
6. Clean up the system daemon, as the person, once a run has passed:

   ```
   sudo docker ps -aq --filter label=fact.run | xargs -r sudo docker rm -f
   sudo docker ps -aq --filter label=fact.light | xargs -r sudo docker rm -f
   sudo docker volume ls -q --filter label=fact.run | xargs -r sudo docker volume rm
   sudo docker volume ls -q --filter label=fact.light | xargs -r sudo docker volume rm
   sudo docker volume ls -q --filter label=fact.repos | xargs -r sudo docker volume rm
   sudo docker volume ls -q --filter label=fact.tools | xargs -r sudo docker volume rm
   sudo docker images -q --filter label=fact.sandbox | xargs -r sudo docker rmi -f
   sudo docker builder prune -af
   ```

If a step fails, `sudo usermod -aG docker factor`, a reboot and `fact runner start` bring the runner back on the system daemon.

## To confirm on the first setup

Write each answer here, under the item, with what was run.

- [ ] Every command above runs as written on Debian 13, and again without harm.
- [ ] `factor` has a sub-id range in `/etc/subuid` and `/etc/subgid`.
- [ ] The setup tool, run after `sudo -iu`, installs and starts the daemon, and makes `rootless` the current context.
- [ ] After a reboot with nobody signed in, the account's `docker.service` and `fact-runner.service` both run, and the runner reaches the daemon.
- [ ] `docker info` shows the storage driver `overlay2` and `rootless` in its security options.
- [ ] A run's limits apply: in a run's container, `/sys/fs/cgroup/cpu.max`, `memory.max` and `pids.max` hold the pool's values.
- [ ] The stock image builds, a run clones over the network, its volume and the read-only tool volumes mount, and the light container works.
- [ ] How long the first stock build and a first run take, against the same on the system daemon (the runner's log has both).
- [ ] `sudo -iu factor docker ps` lists the runner's containers.
- [ ] Each step of Prepare the server and the account's block that confused, or stopped, the person setting it up.
