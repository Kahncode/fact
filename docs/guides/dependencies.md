# Dependencies and tools

Where a dependency comes from: the image, or an install step ahead of the work. Read this before adding a tool, a
binary, a package or a download to a test, a script, a CI job, an image or a fact process.

## The rule

**Setup installs; work never does.**

- **Setup** is any step whose job is to prepare a machine: building an image, `scripts/setup.py`, the install step at
  the start of a CI job, a person running `fact runner join` or `configure`. Installing is its purpose.
- **Work** is everything after it: a run's steps, a test, a CI job's checks, the API, a worker or a runner serving. It
  finds its tools already there, or fails at once with the command that installs them.

To tell them apart, ask what happens if the network is down. Setup failing then is expected, and whoever started it sees
why. Work failing then is a sound change turned red.

It is provided ahead, in the first of these places that fits:

| Where it is used | Where it is provided |
| --- | --- |
| A run's sandbox (agents, checks, tests) | The sandbox image, at build |
| A hosted service | Its image in `docker/`, at build |
| CI | The image the job runs in or, without one, the install step at the start of the job, from GitHub's cache |
| A developer's machine | `scripts/setup.py`, once, into `~/.fact/tools/`, shared by every checkout and worktree: Windows Firewall keeps its rules by executable path, and asked again for each worktree's own copy. `fact dev` offers to install the Temporal CLI there when a person at the terminal has none |
| A runner's host | Its setup: `fact runner join` and `configure` run a harness's official installer once the person agrees. Checked when the runner starts |

## The antipattern: live downloads

It has two shapes:

1. A test, or a library it calls, downloads what it needs on first use. Sound code then fails on the network, in the
   middle of the tests.
2. An install step downloads from the internet on every run, with no cache and a single attempt. It is in the right
   place, but every run of every job is one more chance to fail.

On 17 Dec 2026 eight CI jobs each downloaded the Temporal CLI and betterleaks on every full run, with one attempt each.
One `502 Bad Gateway` in one job turned a sound PR red and stopped its run until a person answered, while the seven
other jobs got the same file within seconds.

A CI job is a machine of its own, so each one installs its tools: once, before all of its tests. That is fine. What the
step must have is a cache, so an unchanged pin reaches no release server, and retries for when it does.

## How an install step downloads

This is for setup nobody watches: CI and images. A person at a terminal sees a failed installer and runs it again.

- **Pinned**: an exact version and its SHA-256, checked before the file is used. The exception is fact's stock image,
  which takes the latest releases ([Versions in the stock image](../spec/sandboxes.md#versions-in-the-stock-image)).
- **Retried**: several attempts with growing delays on a network error, a timeout, a 429 or a 5xx. Another 4xx fails at
  once.
- **Cached** between CI runs: keyed on the version and checksum, so an unchanged pin downloads no release.
- **Shared**: one downloader and one install step that every job reuses, never a new `urlopen` or `curl` copied from a
  neighbour. The downloader is `fact.core.release_download` (`fetch(url, sha256)`); the pins name their release beside
  it (`fact.core.betterleaks`, `core/src/fact/core/temporal_cli.py`, `testing/temporal_test_server.py`);
  `scripts/install_tools.py` installs them into `~/.fact/tools/`, for `scripts/setup.py` and for CI's install step, the
  local action `.github/actions/tools`, which restores `~/.fact/tools/` from GitHub's cache first.
  `scripts/release_downloads.py` (CI's `lint`, pre-commit) refuses a release download anywhere else, and a `curl` or
  `wget` in a workflow.
- **Clear when it fails**: the error names the URL and the last failure.

Package managers (`uv`, `pnpm`) follow the same rule through their lockfile and a cache that keeps the packages
themselves. Check that it does: `setup-uv` drops downloaded wheels from its cache by default, so fact's CI sets
`prune-cache: false`, and caches pnpm's store per lockfile.

Only `main` writes GitHub's cache; a pull request reads it. A PR's entries would serve no other PR, and the cache holds
10 GB. A job that syncs nothing turns `setup-uv`'s cache off, so its empty cache never takes the key of the jobs that
do.

An image's `curl` retries a network error or a 5xx (`--retry 5 --retry-connrefused`) and writes to a file before
extracting it, never into a pipe a retry would append to. A value that changes on every commit (the commit's SHA) is set
below the dependency layers, so a code change reuses them.

## Before you add a dependency

1. Is it in the image already, or can it be? Then add it there and stop.
2. Otherwise, add it to the shared install step, ahead of the tests.
3. Does a second CI run with the same pin download it again? The answer is no: it comes from the cache.
4. What happens on a 502? The answer is a retry, never a red PR.

A bare download already in the code is no precedent: do not copy it.
