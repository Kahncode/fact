# Dependencies and tools

Where a dependency comes from: the image, or one install step ahead of the work. Read this before adding a tool, a binary, a package or a download to a test, a script, a CI job, an image or a fact process.

## The rule

**The code that uses a dependency never fetches it.** It finds it already there, or fails at once with the command that installs it.

Each dependency is downloaded once, ahead, in the first of these places that fits:

| Where it is used | Where it is provided |
| --- | --- |
| A run's sandbox (agents, checks, tests) | The sandbox image, at build |
| A hosted service | Its image in `docker/`, at build |
| CI | An image the job already runs in or, without one, one preparation job that fills GitHub's cache; the jobs that use it only restore it |
| A developer's machine | `scripts/setup.py`, once, into `.tools/` |
| A runner's host | Its setup, checked when the runner starts |

## The antipattern: every consumer downloads its own copy

It keeps coming back in a new shape, each one looking like a fix of the last:

1. A test, or a library it calls, downloads a server on first use.
2. The download moves to a step of the same CI job. The test no longer downloads, but every job still does, on every run.
3. The next tool copies that step, so the number of downloads grows with jobs times tools.

On 17 Dec 2026 eight CI jobs each downloaded the Temporal CLI and betterleaks on every full run, with one attempt each. One `502 Bad Gateway` in one job turned a sound PR red and stopped its run until a person answered, while the seven other jobs got the same file within seconds.

Moving a download earlier in the same job is not "installed ahead". If N jobs run the step, it is N downloads and N chances to fail.

## How to download, in the one place that does

- **Pinned**: an exact version and its SHA-256, checked before the file is used.
- **Retried**: several attempts with growing delays on a network error, a timeout, a 429 or a 5xx. Another 4xx fails at once.
- **Cached**: keyed on the version and checksum, so an unchanged pin downloads nothing.
- **Shared**: through the downloader that exists already, never a new `urlopen` or `curl` copied from a neighbour.
- **Clear when it fails**: the error names the URL and the last failure.

Package managers (`uv`, `pnpm`) follow the same rule through their lockfile and a cache that keeps the packages themselves. Check that it does: `setup-uv` drops downloaded wheels from its cache by default.

## Before you add a dependency

1. Is it in the image already, or can it be? Then add it there and stop.
2. Otherwise, which single step installs it for everyone who needs it? Extend that step; never add one per job.
3. How many times does one CI run download it? The answer is one at most, and none when the pin did not change.
4. What happens on a 502? The answer is a retry, never a red PR.

A change that copies an existing download step repeats the antipattern, even when the code around it already does. Fix the shared step, or say in the PR why it cannot be.
